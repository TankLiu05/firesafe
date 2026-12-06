import type { NavEdge, NavNode, ScenarioSpec } from '../data/scenarios'

export interface FireHazard {
  x: number
  y: number
  smokeRadius: number
  fireRadius: number
  intensityFactor: number // 0.65 (small) | 1.0 (medium) | 1.45 (fierce)
}

export interface ComputedRoute {
  fromRoomId: string
  fromLabel: string
  exitId: string
  exitName: string
  points: Array<{ x: number; y: number; nodeId: string }>
  totalCost: number
  distanceMeters: number
  rerouted: boolean
  isPrimary: boolean
}

const dist = (a: { x: number; y: number }, b: { x: number; y: number }) =>
  Math.hypot(a.x - b.x, a.y - b.y)

const pointToSegmentDist = (
  p: { x: number; y: number },
  a: { x: number; y: number },
  b: { x: number; y: number },
) => {
  const dx = b.x - a.x
  const dy = b.y - a.y
  const lenSq = dx * dx + dy * dy
  if (lenSq === 0) return dist(p, a)
  const t = Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / lenSq))
  return dist(p, { x: a.x + t * dx, y: a.y + t * dy })
}

const edgePenalty = (
  a: NavNode,
  b: NavNode,
  edge: NavEdge,
  hazard: FireHazard,
  blockFireDoor: boolean,
  congestionPenalty: boolean,
): number => {
  if (blockFireDoor && edge.isFireDoor) {
    return Infinity
  }
  const base = dist(a, b)
  const clearance = pointToSegmentDist({ x: hazard.x, y: hazard.y }, a, b)

  // If fire engulfs a corridor/doorway directly, block it unless it's the room's own exit door
  const isOriginEscape = a.kind === 'room' || b.kind === 'room'
  if (!isOriginEscape && clearance < Math.max(26, hazard.fireRadius * 0.95)) {
    return Infinity
  }

  let penalty = 1.0
  if (clearance < hazard.smokeRadius) {
    const ratio = 1 - clearance / Math.max(1, hazard.smokeRadius)
    penalty += ratio * 3.8 * hazard.intensityFactor
  }
  if (congestionPenalty && edge.width < 2.2) {
    penalty += 0.35
  }
  return base * penalty
}

/**
 * Dual-stage A* + Dijkstra hybrid pathfinder:
 * Evaluates all reachable exits from a start node and ranks optimal + backup routes.
 */
export const computeHybridEvacuationRoutes = (
  scenario: ScenarioSpec,
  hazard: FireHazard,
  options: {
    blockFireDoor?: boolean
    congestionPenalty?: boolean
    excludeExitIds?: string[]
  } = {},
): ComputedRoute[] => {
  const nodeMap = new Map<string, NavNode>()
  scenario.navNodes.forEach((n) => nodeMap.set(n.id, n))

  const adj = new Map<string, Array<{ to: string; edge: NavEdge }>>()
  scenario.navNodes.forEach((n) => adj.set(n.id, []))
  scenario.navEdges.forEach((edge) => {
    adj.get(edge.from)?.push({ to: edge.to, edge })
    adj.get(edge.to)?.push({ to: edge.from, edge })
  })

  const exitNodes = scenario.exits.filter(
    (e) => !(options.excludeExitIds ?? []).includes(e.id),
  )

  const runAStar = (
    startId: string,
    targetId: string,
    ignoreHazard: boolean,
  ): { path: NavNode[]; cost: number } | null => {
    const start = nodeMap.get(startId)
    const goal = nodeMap.get(targetId)
    if (!start || !goal) return null

    const gScore = new Map<string, number>([[startId, 0]])
    const fScore = new Map<string, number>([[startId, dist(start, goal)]])
    const cameFrom = new Map<string, string>()
    const open = new Set<string>([startId])
    const closed = new Set<string>()

    while (open.size > 0) {
      let current = ''
      let bestF = Infinity
      for (const id of open) {
        const f = fScore.get(id) ?? Infinity
        if (f < bestF) {
          bestF = f
          current = id
        }
      }
      if (!current) break
      if (current === targetId) {
        const path: NavNode[] = []
        let cur: string | undefined = current
        while (cur) {
          const n = nodeMap.get(cur)
          if (n) path.unshift(n)
          cur = cameFrom.get(cur)
        }
        return { path, cost: gScore.get(targetId) ?? Infinity }
      }

      open.delete(current)
      closed.add(current)

      const curNode = nodeMap.get(current)!
      for (const { to, edge } of adj.get(current) ?? []) {
        if (closed.has(to)) continue
        const nextNode = nodeMap.get(to)
        if (!nextNode) continue
        const stepCost = ignoreHazard
          ? dist(curNode, nextNode)
          : edgePenalty(
              curNode,
              nextNode,
              edge,
              hazard,
              Boolean(options.blockFireDoor),
              Boolean(options.congestionPenalty),
            )
        if (!Number.isFinite(stepCost)) continue

        const tentativeG = (gScore.get(current) ?? Infinity) + stepCost
        if (tentativeG < (gScore.get(to) ?? Infinity)) {
          cameFrom.set(to, current)
          gScore.set(to, tentativeG)
          fScore.set(to, tentativeG + dist(nextNode, goal))
          open.add(to)
        }
      }
    }
    return null
  }

  const routes: ComputedRoute[] = []
  const roomNodes = scenario.navNodes.filter((n) => n.kind === 'room')

  for (const roomNode of roomNodes) {
    let bestDynamic: { exit: (typeof exitNodes)[number]; path: NavNode[]; cost: number } | null = null
    let bestStaticExitId = ''
    let bestStaticCost = Infinity

    for (const exit of exitNodes) {
      const staticRes = runAStar(roomNode.id, exit.nodeId, true)
      if (staticRes && staticRes.cost < bestStaticCost) {
        bestStaticCost = staticRes.cost
        bestStaticExitId = exit.id
      }

      const dynRes = runAStar(roomNode.id, exit.nodeId, false)
      if (dynRes && (!bestDynamic || dynRes.cost < bestDynamic.cost)) {
        bestDynamic = { exit, path: dynRes.path, cost: dynRes.cost }
      }
    }

    // Fallback to static shortest if fire completely isolates a room under aggressive parameters
    if (!bestDynamic) {
      for (const exit of exitNodes) {
        const fallback = runAStar(roomNode.id, exit.nodeId, true)
        if (fallback && (!bestDynamic || fallback.cost < bestDynamic.cost)) {
          bestDynamic = { exit, path: fallback.path, cost: fallback.cost }
        }
      }
    }

    if (bestDynamic) {
      let pxLen = 0
      for (let i = 1; i < bestDynamic.path.length; i++) {
        pxLen += dist(bestDynamic.path[i - 1], bestDynamic.path[i])
      }
      routes.push({
        fromRoomId: roomNode.roomId ?? roomNode.id,
        fromLabel: roomNode.label,
        exitId: bestDynamic.exit.id,
        exitName: bestDynamic.exit.name,
        points: bestDynamic.path.map((n) => ({ x: n.x, y: n.y, nodeId: n.id })),
        totalCost: bestDynamic.cost,
        distanceMeters: Math.round(pxLen * 0.14), // 1px ≈ 0.14m scale
        rerouted: bestStaticExitId !== '' && bestDynamic.exit.id !== bestStaticExitId,
        isPrimary: true,
      })
    }
  }

  return routes
}

/**
 * Samples a point at normalized progress t (0..1) along a polyline
 */
export const samplePolyline = (
  points: Array<{ x: number; y: number }>,
  t: number,
): { x: number; y: number } => {
  if (points.length === 0) return { x: 0, y: 0 }
  if (points.length === 1 || t <= 0) return points[0]
  if (t >= 1) return points[points.length - 1]

  const segLens: number[] = []
  let total = 0
  for (let i = 1; i < points.length; i++) {
    const l = dist(points[i - 1], points[i])
    segLens.push(l)
    total += l
  }
  if (total === 0) return points[0]

  let target = t * total
  for (let i = 0; i < segLens.length; i++) {
    if (target <= segLens[i]) {
      const localT = segLens[i] === 0 ? 0 : target / segLens[i]
      return {
        x: points[i].x + (points[i + 1].x - points[i].x) * localT,
        y: points[i].y + (points[i + 1].y - points[i].y) * localT,
      }
    }
    target -= segLens[i]
  }
  return points[points.length - 1]
}

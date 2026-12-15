import type {
  PlanData,
  PlanEdge,
  PlanPoint,
  PlanWallElement,
  SemanticBox,
  WallMaterial,
} from '../types/building-model'

export interface WallSnapResult {
  point: PlanPoint
  kind: 'endpoint' | 'edge' | 'align' | 'none'
  alignX?: number
  alignZ?: number
}

export const WALL_MATERIAL_LABEL: Record<WallMaterial, string> = {
  masonry: '普通砌体',
  fire_wall: '防火隔墙',
  partition: '轻质隔墙',
}

export function buildWallPolygon(start: PlanPoint, end: PlanPoint, thickness: number): PlanPoint[] {
  const dx = end.x - start.x
  const dz = end.z - start.z
  const len = Math.hypot(dx, dz) || 1e-6
  const nx = (-dz / len) * (thickness / 2)
  const nz = (dx / len) * (thickness / 2)
  return [
    { x: Number((start.x + nx).toFixed(4)), z: Number((start.z + nz).toFixed(4)) },
    { x: Number((end.x + nx).toFixed(4)), z: Number((end.z + nz).toFixed(4)) },
    { x: Number((end.x - nx).toFixed(4)), z: Number((end.z - nz).toFixed(4)) },
    { x: Number((start.x - nx).toFixed(4)), z: Number((start.z - nz).toFixed(4)) },
  ]
}

export function getWallEndpoints(
  wall: PlanWallElement,
  edges: PlanEdge[] = [],
): { start: PlanPoint; end: PlanPoint } {
  if (wall.start && wall.end) {
    return { start: wall.start, end: wall.end }
  }
  const edge = edges.find((e) => e.id === wall.edgeId || e.id === wall.id)
  if (edge) {
    return { start: edge.start, end: edge.end }
  }
  const poly = wall.polygon
  if (poly.length >= 4) {
    const p0 = poly[0]!
    const p1 = poly[1]!
    const p2 = poly[2]!
    const p3 = poly[3]!
    const d01 = Math.hypot(p1.x - p0.x, p1.z - p0.z)
    const d12 = Math.hypot(p2.x - p1.x, p2.z - p1.z)
    if (d01 >= d12) {
      return {
        start: { x: (p0.x + p3.x) / 2, z: (p0.z + p3.z) / 2 },
        end: { x: (p1.x + p2.x) / 2, z: (p1.z + p2.z) / 2 },
      }
    }
    return {
      start: { x: (p0.x + p1.x) / 2, z: (p0.z + p1.z) / 2 },
      end: { x: (p2.x + p3.x) / 2, z: (p2.z + p3.z) / 2 },
    }
  }
  return { start: { x: 0, z: 0 }, end: { x: 0, z: 0 } }
}

export function wallLengthMeters(wall: PlanWallElement, edges: PlanEdge[] = []): number {
  const { start, end } = getWallEndpoints(wall, edges)
  return Math.hypot(end.x - start.x, end.z - start.z)
}

export function projectPointToSegment(
  pt: PlanPoint,
  a: PlanPoint,
  b: PlanPoint,
): { closest: PlanPoint; dist: number; t: number } {
  const dx = b.x - a.x
  const dz = b.z - a.z
  const lenSq = dx * dx + dz * dz
  if (lenSq < 1e-8) {
    return { closest: { ...a }, dist: Math.hypot(pt.x - a.x, pt.z - a.z), t: 0 }
  }
  const t = Math.max(0, Math.min(1, ((pt.x - a.x) * dx + (pt.z - a.z) * dz) / lenSq))
  const cx = a.x + dx * t
  const cz = a.z + dz * t
  return { closest: { x: cx, z: cz }, dist: Math.hypot(pt.x - cx, pt.z - cz), t }
}

export function snapWallPoint(
  pt: PlanPoint,
  walls: PlanWallElement[],
  edges: PlanEdge[] = [],
  endpointRadius = 0.35,
  edgeRadius = 0.25,
  alignRadius = 0.16,
): WallSnapResult {
  let bestEnd: PlanPoint | null = null
  let bestEndDist = endpointRadius
  const candidatePoints: PlanPoint[] = []
  for (const wall of walls) {
    if (wall.disabled || wall.status === 'disabled') continue
    const { start, end } = getWallEndpoints(wall, edges)
    candidatePoints.push(start, end)
    for (const candidate of [start, end]) {
      const d = Math.hypot(pt.x - candidate.x, pt.z - candidate.z)
      if (d <= bestEndDist) {
        bestEndDist = d
        bestEnd = { x: Number(candidate.x.toFixed(3)), z: Number(candidate.z.toFixed(3)) }
      }
    }
  }
  if (bestEnd) return { point: bestEnd, kind: 'endpoint' }

  let bestEdge: PlanPoint | null = null
  let bestEdgeDist = edgeRadius
  for (const wall of walls) {
    if (wall.disabled || wall.status === 'disabled') continue
    const { start, end } = getWallEndpoints(wall, edges)
    const { closest, dist } = projectPointToSegment(pt, start, end)
    if (dist <= bestEdgeDist) {
      bestEdgeDist = dist
      bestEdge = { x: Number(closest.x.toFixed(3)), z: Number(closest.z.toFixed(3)) }
    }
  }
  if (bestEdge) return { point: bestEdge, kind: 'edge' }

  let alignX: number | undefined
  let alignZ: number | undefined
  let bestAx = alignRadius
  let bestAz = alignRadius
  for (const cp of candidatePoints) {
    const dx = Math.abs(pt.x - cp.x)
    const dz = Math.abs(pt.z - cp.z)
    if (dx <= bestAx) {
      bestAx = dx
      alignX = Number(cp.x.toFixed(3))
    }
    if (dz <= bestAz) {
      bestAz = dz
      alignZ = Number(cp.z.toFixed(3))
    }
  }
  if (alignX !== undefined || alignZ !== undefined) {
    return {
      point: {
        x: alignX !== undefined ? alignX : Number(pt.x.toFixed(3)),
        z: alignZ !== undefined ? alignZ : Number(pt.z.toFixed(3)),
      },
      kind: 'align',
      alignX,
      alignZ,
    }
  }

  return { point: { x: Number(pt.x.toFixed(3)), z: Number(pt.z.toFixed(3)) }, kind: 'none' }
}

export function applyWallOrthoAssist(start: PlanPoint, end: PlanPoint, forceOrtho: boolean): PlanPoint {
  const dx = end.x - start.x
  const dz = end.z - start.z
  const len = Math.hypot(dx, dz)
  if (len < 0.05) return end
  const angle = Math.atan2(dz, dx)
  const nearestQuarter = Math.round(angle / (Math.PI / 2)) * (Math.PI / 2)
  if (forceOrtho || Math.abs(angle - nearestQuarter) <= (6 * Math.PI) / 180) {
    return {
      x: Number((start.x + Math.cos(nearestQuarter) * len).toFixed(3)),
      z: Number((start.z + Math.sin(nearestQuarter) * len).toFixed(3)),
    }
  }
  return end
}

export function createManualWall(
  start: PlanPoint,
  end: PlanPoint,
  existingWalls: PlanWallElement[],
  thickness = 0.2,
  height = 3.0,
): PlanWallElement {
  let seq = 1
  const used = new Set(existingWalls.map((w) => w.id))
  while (used.has(`MW${seq}`)) seq += 1
  const id = `MW${seq}`
  const cleanStart = { x: Number(start.x.toFixed(3)), z: Number(start.z.toFixed(3)) }
  const cleanEnd = { x: Number(end.x.toFixed(3)), z: Number(end.z.toFixed(3)) }
  return {
    id,
    edgeId: id,
    start: cleanStart,
    end: cleanEnd,
    polygon: buildWallPolygon(cleanStart, cleanEnd, thickness),
    thickness: Number(thickness.toFixed(2)),
    height: Number(height.toFixed(2)),
    isOuter: false,
    wallMaterial: 'masonry',
    confidence: 1,
    method: 'manual_2d',
    source: 'manual',
    disabled: false,
    status: 'confirmed',
  }
}

function pointInPoly(pt: PlanPoint, polygon: PlanPoint[]): boolean {
  if (polygon.length < 3) return false
  let inside = false
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const xi = polygon[i]!.x
    const zi = polygon[i]!.z
    const xj = polygon[j]!.x
    const zj = polygon[j]!.z
    const intersect = (zi > pt.z) !== (zj > pt.z) && pt.x < ((xj - xi) * (pt.z - zi)) / (zj - zi + 1e-12) + xi
    if (intersect) inside = !inside
  }
  return inside
}

export function hitTestWall(
  pt: PlanPoint,
  walls: PlanWallElement[],
  edges: PlanEdge[] = [],
  minReach = 0.24,
): PlanWallElement | null {
  // 1. Exact polygon containment first so clicking inside any wall block matches visually
  let insideBest: PlanWallElement | null = null
  let insideBestDist = Infinity
  for (const wall of walls) {
    if (!pointInPoly(pt, wall.polygon)) continue
    const { start, end } = getWallEndpoints(wall, edges)
    const { dist } = projectPointToSegment(pt, start, end)
    if (dist < insideBestDist) {
      insideBestDist = dist
      insideBest = wall
    }
  }
  if (insideBest) return insideBest

  // 2. Fallback near centerline for thin or zoomed-out walls
  let best: PlanWallElement | null = null
  let bestDist = Infinity
  for (const wall of walls) {
    const { start, end } = getWallEndpoints(wall, edges)
    const { dist } = projectPointToSegment(pt, start, end)
    const reach = Math.max(wall.thickness * 0.72, minReach)
    if (dist <= reach && dist < bestDist) {
      bestDist = dist
      best = wall
    }
  }
  return best
}

export function alignWallToNeighbors(
  target: PlanWallElement,
  allWalls: PlanWallElement[],
  edges: PlanEdge[] = [],
): { start: PlanPoint; end: PlanPoint; polygon: PlanPoint[] } {
  const others = allWalls.filter((w) => w.id !== target.id && !(w.disabled || w.status === 'disabled'))
  const { start, end } = getWallEndpoints(target, edges)
  const snappedStart = snapWallPoint(start, others, edges, 0.28, 0.22, 0.14).point
  let snappedEnd = snapWallPoint(end, others, edges, 0.28, 0.22, 0.14).point
  // Snap near-horizontal or near-vertical walls strictly orthogonal if <= 2.5 degrees
  const dx = snappedEnd.x - snappedStart.x
  const dz = snappedEnd.z - snappedStart.z
  const len = Math.hypot(dx, dz)
  if (len > 0.05) {
    const ang = Math.atan2(dz, dx)
    const quarter = Math.round(ang / (Math.PI / 2)) * (Math.PI / 2)
    if (Math.abs(ang - quarter) <= (2.5 * Math.PI) / 180) {
      snappedEnd = {
        x: Number((snappedStart.x + Math.cos(quarter) * len).toFixed(3)),
        z: Number((snappedStart.z + Math.sin(quarter) * len).toFixed(3)),
      }
    }
  }
  return {
    start: snappedStart,
    end: snappedEnd,
    polygon: buildWallPolygon(snappedStart, snappedEnd, target.thickness || 0.2),
  }
}

/**
 * Syncs 2D plan walls cleanly back into 3D SemanticBox[] walls without destroying
 * original auto-detected window sill / door header cutouts on unmodified walls.
 */
export function syncPlanWallsToSemanticWalls(
  plan: PlanData,
  currentSemanticWalls: SemanticBox[],
): SemanticBox[] {
  const edges = plan.graph?.edges ?? []
  const autoBase = currentSemanticWalls.filter((box) => box.recognition?.method !== 'manual_2d')
  const disabledWalls = plan.walls.filter((w) => w.source !== 'manual' && (w.disabled || w.status === 'disabled'))
  const modifiedAutoWalls = plan.walls.filter((w) => w.source !== 'manual' && !(w.disabled || w.status === 'disabled') && w.status === 'modified')

  const autoWallsUpdated = autoBase.map((box) => {
    const pos: PlanPoint = { x: box.position.x, z: box.position.z }
    const boxRot = box.rotationY
    const matchesWall = (w: PlanWallElement): boolean => {
      const { start, end } = getWallEndpoints(w, edges)
      const { dist } = projectPointToSegment(pos, start, end)
      if (dist > Math.max(w.thickness, box.dimensions.depth) * 0.8 + 0.14) return false
      const wallRot = -Math.atan2(end.z - start.z, end.x - start.x)
      const diff = Math.abs(Math.atan2(Math.sin(wallRot - boxRot), Math.cos(wallRot - boxRot)))
      const wrapped = Math.min(diff, Math.abs(Math.PI - diff))
      return wrapped <= (14 * Math.PI) / 180
    }

    const hitDisabled = disabledWalls.some(matchesWall)
    if (hitDisabled) {
      return { ...box, disabled: true }
    }
    const hitModified = modifiedAutoWalls.find(matchesWall)
    if (hitModified) {
      return {
        ...box,
        disabled: false,
        isOuter: hitModified.isOuter,
      }
    }
    return { ...box, disabled: false }
  })

  const manualBoxes: SemanticBox[] = plan.walls
    .filter((w) => w.source === 'manual' && !(w.disabled || w.status === 'disabled'))
    .map((w) => {
      const { start, end } = getWallEndpoints(w, edges)
      const len = Math.max(0.1, Math.hypot(end.x - start.x, end.z - start.z))
      const height = w.height ?? 3.0
      return {
        type: 'wall' as const,
        position: {
          x: Number(((start.x + end.x) / 2).toFixed(4)),
          y: Number((height / 2).toFixed(4)),
          z: Number(((start.z + end.z) / 2).toFixed(4)),
        },
        dimensions: {
          width: Number(len.toFixed(4)),
          height: Number(height.toFixed(4)),
          depth: Number((w.thickness || 0.2).toFixed(4)),
        },
        rotationY: Number((-Math.atan2(end.z - start.z, end.x - start.x)).toFixed(6)),
        confidence: 1,
        paired: false,
        isOuter: w.isOuter,
        recognition: {
          method: 'manual_2d',
          layer: 'MANUAL_WALL',
          sourceHandle: w.id,
        },
      }
    })

  return [...autoWallsUpdated, ...manualBoxes]
}

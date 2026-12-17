import type { CombustibleTag, PlanCombustibleZone, SemanticBox } from '../types/building-model'

export interface ClusteredFurnitureBlock {
  id: string
  x: number
  z: number
  width: number
  depth: number
  height: number
  segmentCount: number
}

export interface StyledBoxPart {
  x: number
  y: number
  z: number
  width: number
  height: number
  depth: number
  color: number
}

interface AABB {
  minX: number
  maxX: number
  minZ: number
  maxZ: number
  maxH: number
}

function boxToAABB(box: SemanticBox): AABB {
  const cos = Math.abs(Math.cos(box.rotationY || 0))
  const sin = Math.abs(Math.sin(box.rotationY || 0))
  const w = Math.min(3.5, Math.max(0.05, box.dimensions?.width ?? 0.3))
  const d = Math.min(3.5, Math.max(0.05, box.dimensions?.depth ?? 0.3))
  const h = Math.min(2.2, Math.max(0.18, box.dimensions?.height ?? 0.72))
  const ex = (w * cos + d * sin) / 2
  const ez = (w * sin + d * cos) / 2
  return {
    minX: box.position.x - ex,
    maxX: box.position.x + ex,
    minZ: box.position.z - ez,
    maxZ: box.position.z + ez,
    maxH: h,
  }
}

/**
 * Merges hundreds/thousands of tiny raw CAD furniture line-boxes into clean,
 * readable furniture footprint volumes so 3D scenes don't look like jagged clutter.
 */
export function clusterSemanticFurniture(
  boxes: SemanticBox[],
  mergeGapMeters = 0.22,
): ClusteredFurnitureBlock[] {
  if (!boxes.length) return []
  const items = boxes.map(boxToAABB)
  const n = items.length
  const parent = new Int32Array(n)
  for (let i = 0; i < n; i++) parent[i] = i

  const find = (x: number): number => {
    let r = x
    while (parent[r] !== r) r = parent[r]!
    let cur = x
    while (parent[cur] !== r) {
      const nxt = parent[cur]!
      parent[cur] = r
      cur = nxt
    }
    return r
  }
  const union = (a: number, b: number) => {
    const ra = find(a)
    const rb = find(b)
    if (ra !== rb) parent[rb] = ra
  }

  // Spatial cell hash to keep clustering O(n) even on 2500+ segments
  const cellSize = 1.0
  const grid = new Map<string, number[]>()
  for (let i = 0; i < n; i++) {
    const b = items[i]!
    const gx0 = Math.floor((b.minX - mergeGapMeters) / cellSize)
    const gx1 = Math.floor((b.maxX + mergeGapMeters) / cellSize)
    const gz0 = Math.floor((b.minZ - mergeGapMeters) / cellSize)
    const gz1 = Math.floor((b.maxZ + mergeGapMeters) / cellSize)
    for (let gx = gx0; gx <= gx1; gx++) {
      for (let gz = gz0; gz <= gz1; gz++) {
        const key = `${gx},${gz}`
        let bucket = grid.get(key)
        if (!bucket) {
          bucket = []
          grid.set(key, bucket)
        }
        for (const j of bucket) {
          const other = items[j]!
          if (
            b.minX - mergeGapMeters <= other.maxX &&
            b.maxX + mergeGapMeters >= other.minX &&
            b.minZ - mergeGapMeters <= other.maxZ &&
            b.maxZ + mergeGapMeters >= other.minZ
          ) {
            union(i, j)
          }
        }
        bucket.push(i)
      }
    }
  }

  const groups = new Map<number, { minX: number; maxX: number; minZ: number; maxZ: number; h: number; count: number }>()
  for (let i = 0; i < n; i++) {
    const root = find(i)
    const b = items[i]!
    const cur = groups.get(root)
    if (!cur) {
      groups.set(root, { minX: b.minX, maxX: b.maxX, minZ: b.minZ, maxZ: b.maxZ, h: b.maxH, count: 1 })
    } else {
      cur.minX = Math.min(cur.minX, b.minX)
      cur.maxX = Math.max(cur.maxX, b.maxX)
      cur.minZ = Math.min(cur.minZ, b.minZ)
      cur.maxZ = Math.max(cur.maxZ, b.maxZ)
      cur.h = Math.max(cur.h, b.maxH)
      cur.count += 1
    }
  }

  const result: ClusteredFurnitureBlock[] = []
  let seq = 1
  for (const g of groups.values()) {
    const w = g.maxX - g.minX
    const d = g.maxZ - g.minZ
    // Filter out tiny isolated stray CAD ticks or unrealistically giant room-spanning merged loops
    if (g.count === 1 && w < 0.25 && d < 0.25) continue
    if (w > 5.5 && d > 5.5) continue
    const clampedW = Math.max(0.28, Math.min(4.2, w))
    const clampedD = Math.max(0.28, Math.min(4.2, d))
    const area = clampedW * clampedD
    const estHeight = g.count >= 12 && area < 1.8 ? 0.85 : area >= 2.2 ? 0.62 : 0.78
    result.push({
      id: `CF${seq++}`,
      x: Number(((g.minX + g.maxX) / 2).toFixed(3)),
      z: Number(((g.minZ + g.maxZ) / 2).toFixed(3)),
      width: Number(clampedW.toFixed(3)),
      depth: Number(clampedD.toFixed(3)),
      height: Number(Math.min(1.6, Math.max(0.42, estHeight)).toFixed(2)),
      segmentCount: g.count,
    })
  }
  return result
}

const TAG_BASE_COLOR: Record<CombustibleTag, number> = {
  sofa_bed: 0xd97706,
  wood_cabinet: 0x92400e,
  elec_rack: 0x7c3aed,
  storage_pile: 0xc2410c,
  kitchen_hazard: 0xe11d48,
  non_combustible: 0x64748b,
}

/**
 * Generates multi-part architectural 3D furniture geometry for user-tagged 2D combustible zones
 * so sofas, cabinets, kitchen counters, and racks read cleanly inside the 3D scene.
 */
export function buildCombustible3DParts(zone: PlanCombustibleZone): StyledBoxPart[] {
  const baseColor = TAG_BASE_COLOR[zone.tag] ?? 0xd97706
  const w = Math.max(0.35, zone.width)
  const d = Math.max(0.35, zone.depth)
  const cx = zone.x
  const cz = zone.z

  if (zone.tag === 'sofa_bed') {
    const seatH = 0.42
    const backH = 0.78
    const backD = Math.min(0.2, d * 0.28)
    return [
      { x: cx, y: seatH / 2, z: cz, width: w, height: seatH, depth: d, color: baseColor },
      { x: cx, y: backH / 2, z: cz - d / 2 + backD / 2, width: w, height: backH, depth: backD, color: 0xb45309 },
    ]
  }

  if (zone.tag === 'wood_cabinet') {
    const h = w * d < 1.2 ? 1.85 : 0.78
    return [
      { x: cx, y: h / 2, z: cz, width: w, height: h, depth: d, color: baseColor },
      { x: cx, y: h + 0.02, z: cz, width: w + 0.03, height: 0.04, depth: d + 0.03, color: 0x78350f },
    ]
  }

  if (zone.tag === 'elec_rack') {
    const h = 1.9
    return [
      { x: cx, y: h / 2, z: cz, width: w, height: h, depth: d, color: 0x312e81 },
      { x: cx, y: h - 0.12, z: cz, width: w * 0.85, height: 0.08, depth: d + 0.02, color: baseColor },
    ]
  }

  if (zone.tag === 'kitchen_hazard') {
    const h = 0.86
    return [
      { x: cx, y: h / 2, z: cz, width: w, height: h, depth: d, color: 0xe2e8f0 },
      { x: cx, y: h + 0.03, z: cz, width: Math.min(0.75, w * 0.6), height: 0.06, depth: Math.min(0.5, d * 0.65), color: baseColor },
    ]
  }

  if (zone.tag === 'storage_pile') {
    return [
      { x: cx, y: 0.35, z: cz, width: w, height: 0.7, depth: d, color: baseColor },
      { x: cx, y: 0.92, z: cz, width: w * 0.68, height: 0.45, depth: d * 0.68, color: 0xf97316 },
    ]
  }

  return [
    { x: cx, y: 0.38, z: cz, width: w, height: 0.76, depth: d, color: baseColor },
  ]
}

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type {
  CombustibleTag,
  PlanCombustibleZone,
  PlanData,
  PlanDoorElement,
  PlanPoint,
  PlanWindowElement,
} from '../types/building-model'
import type { SimFrame, SimOccupantItem } from '../services/simulation-api'
import { getCombustiblePreset } from '../utils/combustible-tags'

export type SimToolMode = 'fire' | 'add-person' | 'toggle-portal' | 'draw-combustible' | 'pan'
export type CrowdRenderMode = 'agents' | 'flow-density' | 'hybrid'

const props = withDefaults(defineProps<{
  plan: PlanData | null
  fireOrigin: PlanPoint | null
  occupants: SimOccupantItem[]
  combustibles?: PlanCombustibleZone[]
  toolMode?: SimToolMode
  drawCombustibleTag?: CombustibleTag
  crowdRenderMode?: CrowdRenderMode
  blockedDoorIds?: string[]
  escapableWindowIds?: string[]
  currentFrame?: SimFrame | null
  nextFrame?: SimFrame | null
  interpAlpha?: number
  frames?: SimFrame[]
  currentFrameIndex?: number
  selectedAgentId?: string | null
  flowVectors?: Array<[number, number, number, number]>
  densityHotspots?: Array<[number, number, number]>
  cellSize?: number
  showSmoke?: boolean
  isRunning?: boolean
}>(), {
  combustibles: () => [],
  toolMode: 'fire',
  drawCombustibleTag: 'sofa_bed',
  crowdRenderMode: 'hybrid',
  blockedDoorIds: () => [],
  escapableWindowIds: () => [],
  currentFrame: null,
  nextFrame: null,
  interpAlpha: 0,
  frames: () => [],
  currentFrameIndex: 0,
  selectedAgentId: null,
  flowVectors: () => [],
  densityHotspots: () => [],
  cellSize: 0.25,
  showSmoke: true,
  isRunning: false,
})

const emit = defineEmits<{
  (event: 'set-fire', point: PlanPoint): void
  (event: 'add-person', point: PlanPoint): void
  (event: 'remove-person', occupantId: string): void
  (event: 'toggle-door', doorId: string): void
  (event: 'toggle-window', windowId: string): void
  (event: 'select-agent', agentId: string | null): void
  (event: 'add-combustible', payload: { x: number; z: number; width: number; depth: number; tag: CombustibleTag }): void
  (event: 'remove-combustible', zoneId: string): void
  (event: 'hover', point: PlanPoint | null): void
  (event: 'zoom-change', percent: number): void
}>()

const host = ref<HTMLDivElement>()
const canvas = ref<HTMLCanvasElement>()

let ctx: CanvasRenderingContext2D | null = null
let cssWidth = 0
let cssHeight = 0
let scale = 1
let fitScale = 1
let offsetX = 0
let offsetY = 0
let dragging = false
let dragMoved = false
let dragStart = { x: 0, y: 0, offsetX: 0, offsetY: 0 }
let resizeObserver: ResizeObserver | null = null

const blockedDoorSet = computed(() => {
  const s = new Set(props.blockedDoorIds)
  for (const id of props.currentFrame?.blockedDoors ?? []) s.add(id)
  return s
})

const escapableWindowSet = computed(() => new Set(props.escapableWindowIds))

const toScreen = (point: PlanPoint): [number, number] => {
  const b = props.plan?.bounds
  if (!b) return [0, 0]
  return [offsetX + (point.x - b.minX) * scale, offsetY + (point.z - b.minZ) * scale]
}

const screenToWorld = (sx: number, sy: number): PlanPoint | null => {
  const b = props.plan?.bounds
  if (!b || scale <= 0) return null
  return {
    x: b.minX + (sx - offsetX) / scale,
    z: b.minZ + (sy - offsetY) / scale,
  }
}

const emitZoom = (): void => {
  if (fitScale <= 0) return
  emit('zoom-change', Math.round((scale / fitScale) * 100))
}

const fitView = (): void => {
  const p = props.plan
  if (!p || cssWidth <= 0 || cssHeight <= 0) return
  const b = p.bounds
  const spanX = Math.max(1, b.maxX - b.minX)
  const spanZ = Math.max(1, b.maxZ - b.minZ)
  const pad = 34
  fitScale = Math.min((cssWidth - pad * 2) / spanX, (cssHeight - pad * 2) / spanZ)
  scale = fitScale
  offsetX = (cssWidth - spanX * scale) / 2
  offsetY = (cssHeight - spanZ * scale) / 2
  emitZoom()
  draw()
}

const zoomBy = (factor: number): void => {
  if (!props.plan) return
  const cx = cssWidth / 2
  const cy = cssHeight / 2
  const world = screenToWorld(cx, cy)
  if (!world) return
  scale = Math.max(fitScale * 0.35, Math.min(scale * factor, fitScale * 30))
  offsetX = cx - (world.x - props.plan.bounds.minX) * scale
  offsetY = cy - (world.z - props.plan.bounds.minZ) * scale
  emitZoom()
  draw()
}

const zoomIn = () => zoomBy(1.25)
const zoomOut = () => zoomBy(0.8)

defineExpose({ fitView, zoomIn, zoomOut })

const drawPolygon = (points: PlanPoint[], fill?: string, stroke?: string, lineWidth = 1): void => {
  if (!ctx || points.length < 2) return
  ctx.beginPath()
  points.forEach((pt, idx) => {
    const [sx, sy] = toScreen(pt)
    if (idx === 0) ctx!.moveTo(sx, sy)
    else ctx!.lineTo(sx, sy)
  })
  ctx.closePath()
  if (fill) {
    ctx.fillStyle = fill
    ctx.fill()
  }
  if (stroke) {
    ctx.strokeStyle = stroke
    ctx.lineWidth = lineWidth
    ctx.stroke()
  }
}

const drawBox = (
  cx: number,
  cz: number,
  width: number,
  depth: number,
  rotY: number,
  fill: string,
  stroke?: string,
  lineWidth = 1,
): void => {
  const ux = Math.cos(rotY)
  const uz = -Math.sin(rotY)
  const nx = Math.sin(rotY)
  const nz = Math.cos(rotY)
  const hw = width / 2
  const hd = depth / 2
  const pts: PlanPoint[] = [
    { x: cx - ux * hw - nx * hd, z: cz - uz * hw - nz * hd },
    { x: cx + ux * hw - nx * hd, z: cz + uz * hw - nz * hd },
    { x: cx + ux * hw + nx * hd, z: cz + uz * hw + nz * hd },
    { x: cx - ux * hw + nx * hd, z: cz - uz * hw + nz * hd },
  ]
  drawPolygon(pts, fill, stroke, lineWidth)
}

const drawGrid = (): void => {
  if (!ctx || !props.plan) return
  const b = props.plan.bounds
  const step = scale >= 24 ? 1 : scale >= 8 ? 5 : 20
  ctx.lineWidth = 1
  ctx.strokeStyle = 'rgba(56, 189, 248, 0.06)'
  for (let x = Math.ceil(b.minX / step) * step; x <= b.maxX; x += step) {
    const [sx] = toScreen({ x, z: b.minZ })
    ctx.beginPath()
    ctx.moveTo(sx, 0)
    ctx.lineTo(sx, cssHeight)
    ctx.stroke()
  }
  for (let z = Math.ceil(b.minZ / step) * step; z <= b.maxZ; z += step) {
    const [, sy] = toScreen({ x: b.minX, z })
    ctx.beginPath()
    ctx.moveTo(0, sy)
    ctx.lineTo(cssWidth, sy)
    ctx.stroke()
  }
}

const drawArrow = (x1: number, y1: number, dx: number, dy: number, color: string, size = 14): void => {
  if (!ctx) return
  const x2 = x1 + dx * size
  const y2 = y1 + dy * size
  const angle = Math.atan2(dy, dx)
  ctx.strokeStyle = color
  ctx.fillStyle = color
  ctx.lineWidth = 1.4
  ctx.beginPath()
  ctx.moveTo(x1, y1)
  ctx.lineTo(x2, y2)
  ctx.stroke()
  ctx.beginPath()
  ctx.moveTo(x2, y2)
  ctx.lineTo(x2 - Math.cos(angle - 0.52) * 4.5, y2 - Math.sin(angle - 0.52) * 4.5)
  ctx.lineTo(x2 - Math.cos(angle + 0.52) * 4.5, y2 - Math.sin(angle + 0.52) * 4.5)
  ctx.closePath()
  ctx.fill()
}

const draw = (): void => {
  if (!ctx) return
  ctx.clearRect(0, 0, cssWidth, cssHeight)
  ctx.fillStyle = '#071525'
  ctx.fillRect(0, 0, cssWidth, cssHeight)

  const p = props.plan
  if (!p) {
    ctx.fillStyle = '#64748b'
    ctx.font = '13px system-ui, sans-serif'
    ctx.textAlign = 'center'
    ctx.fillText('暂无二维平面图，请先上传 DXF 或从二维工作台同步图纸', cssWidth / 2, cssHeight / 2)
    ctx.textAlign = 'left'
    return
  }

  drawGrid()

  // 1. Rooms
  p.rooms.forEach((room) => {
    drawPolygon(room.polygon, 'rgba(30, 58, 95, 0.34)', 'rgba(56, 189, 248, 0.16)', 1)
  })

  // 2. Crowd Density Heatmap + Flow Vectors (for flow-density / hybrid modes)
  if ((props.crowdRenderMode === 'flow-density' || props.crowdRenderMode === 'hybrid') && props.densityHotspots.length) {
    const cellPx = Math.max(8, props.cellSize * scale * 2.1)
    props.densityHotspots.forEach(([wx, wz, weight]) => {
      const [sx, sy] = toScreen({ x: wx, z: wz })
      const grad = ctx!.createRadialGradient(sx, sy, 0, sx, sy, cellPx)
      const alpha = Math.min(0.45, weight * 0.42)
      grad.addColorStop(0, `rgba(56, 189, 248, ${alpha})`)
      grad.addColorStop(1, 'rgba(56, 189, 248, 0)')
      ctx!.fillStyle = grad
      ctx!.beginPath()
      ctx!.arc(sx, sy, cellPx, 0, Math.PI * 2)
      ctx!.fill()
    })
  }

  const frame = props.currentFrame
  const activeFlowVectors = frame?.flowVectors?.length ? frame.flowVectors : props.flowVectors
  if ((props.crowdRenderMode === 'flow-density' || props.crowdRenderMode === 'hybrid') && activeFlowVectors.length) {
    const arrowColor = props.crowdRenderMode === 'flow-density' ? 'rgba(52, 211, 153, 0.85)' : 'rgba(52, 211, 153, 0.42)'
    activeFlowVectors.forEach(([wx, wz, vx, vz]) => {
      const [sx, sy] = toScreen({ x: wx, z: wz })
      drawArrow(sx, sy, vx, vz, arrowColor, Math.min(18, Math.max(10, scale * 0.55)))
    })
  }

  // 2b. Furniture / Combustible Zones
  const ignitedSet = new Set(frame?.ignitedZones ?? [])
  const zoneList = props.combustibles.length ? props.combustibles : (p.combustibles ?? [])
  zoneList.forEach((zone) => {
    const preset = getCombustiblePreset(zone.tag)
    const isIgnited = ignitedSet.has(zone.id)
    drawBox(
      zone.x,
      zone.z,
      zone.width,
      zone.depth,
      0,
      isIgnited ? 'rgba(239, 68, 68, 0.42)' : preset.fillAlpha,
      isIgnited ? '#fca5a5' : preset.color,
      isIgnited ? 2.0 : 1.1,
    )
    if (scale >= 12 || isIgnited) {
      const [zx, zy] = toScreen({ x: zone.x, z: zone.z })
      ctx!.font = '600 9px system-ui, sans-serif'
      ctx!.textAlign = 'center'
      ctx!.fillStyle = isIgnited ? '#fecaca' : '#e2e8f0'
      ctx!.fillText(isIgnited ? `${zone.id} 燃` : zone.label, zx, zy + 3)
      ctx!.textAlign = 'left'
    }
  })

  // 3. Smoke & Flame expansion layers (strictly constrained by walls)
  if (frame) {
    const radiusPx = Math.max(6, props.cellSize * scale * 1.45)
    if (props.showSmoke && frame.smokeCells.length) {
      frame.smokeCells.forEach(([wx, wz, level]) => {
        const [sx, sy] = toScreen({ x: wx, z: wz })
        const alpha = Math.min(0.62, level * 0.58)
        ctx!.fillStyle = `rgba(148, 163, 184, ${alpha})`
        ctx!.beginPath()
        ctx!.arc(sx, sy, radiusPx * 1.15, 0, Math.PI * 2)
        ctx!.fill()
      })
    }
    if (frame.fireCells.length) {
      frame.fireCells.forEach(([wx, wz, level]) => {
        const [sx, sy] = toScreen({ x: wx, z: wz })
        const r = Math.max(5, props.cellSize * scale * (1.2 + level * 0.5))
        ctx!.fillStyle = level >= 0.65
          ? `rgba(239, 68, 68, ${Math.min(0.88, level)})`
          : `rgba(249, 115, 22, ${Math.min(0.75, level * 0.85)})`
        ctx!.beginPath()
        ctx!.arc(sx, sy, r, 0, Math.PI * 2)
        ctx!.fill()
      })
    }
  }

  // 4. Stairs (usable fire escape with architectural treads & landing) & Elevators (forbidden red)
  ;(p.stairs ?? []).forEach((stair) => {
    const ux = Math.cos(stair.rotationY)
    const uz = -Math.sin(stair.rotationY)
    const nx = Math.sin(stair.rotationY)
    const nz = Math.cos(stair.rotationY)
    const toWorld = (lx: number, lz: number): PlanPoint => ({
      x: stair.x + ux * lx + nx * lz,
      z: stair.z + uz * lx + nz * lz,
    })
    const hw = stair.width / 2
    const hd = stair.depth / 2
    const landing = Math.min(stair.landingDepth || 1.2, stair.depth * 0.55)
    const landingZ = -hd + landing
    const well = Math.max(0.04, stair.wellGap ?? 0.06)
    const runSteps = Math.max(2, (stair.stepsFirst || 9) - 1)
    const tread = (stair.depth - landing) / runSteps

    const outer = [toWorld(-hw, -hd), toWorld(hw, -hd), toWorld(hw, hd), toWorld(-hw, hd)]
    drawPolygon(outer, 'rgba(16, 185, 129, 0.14)', '#10b981', 1.3)

    const drawSeg = (a: PlanPoint, b: PlanPoint, color: string, lineWidth = 1) => {
      const [x1, y1] = toScreen(a)
      const [x2, y2] = toScreen(b)
      ctx!.strokeStyle = color
      ctx!.lineWidth = lineWidth
      ctx!.beginPath()
      ctx!.moveTo(x1, y1)
      ctx!.lineTo(x2, y2)
      ctx!.stroke()
    }
    drawSeg(toWorld(-hw, landingZ), toWorld(hw, landingZ), '#34d399', 1.2)
    if (stair.flights >= 2) {
      drawSeg(toWorld(-well / 2, landingZ), toWorld(-well / 2, hd), '#10b981', 1.1)
      drawSeg(toWorld(well / 2, landingZ), toWorld(well / 2, hd), '#10b981', 1.1)
    }
    for (let i = 1; i < runSteps; i += 1) {
      const z = landingZ + i * tread
      if (stair.flights >= 2) {
        drawSeg(toWorld(-hw, z), toWorld(-well / 2, z), 'rgba(52, 211, 153, 0.72)', 0.9)
        drawSeg(toWorld(well / 2, z), toWorld(hw, z), 'rgba(52, 211, 153, 0.72)', 0.9)
      } else {
        drawSeg(toWorld(-hw, z), toWorld(hw, z), 'rgba(52, 211, 153, 0.72)', 0.9)
      }
    }
    if (scale >= 12) {
      const [sx, sy] = toScreen({ x: stair.x, z: stair.z - hd + landing * 0.48 })
      ctx!.fillStyle = '#6ee7b7'
      ctx!.font = '600 10px system-ui, sans-serif'
      ctx!.textAlign = 'center'
      ctx!.fillText('疏散楼梯', sx, sy + 3)
      ctx!.textAlign = 'left'
    }
  })

  ;(p.elevators ?? []).forEach((elev) => {
    const ux = Math.cos(elev.rotationY)
    const uz = -Math.sin(elev.rotationY)
    const nx = Math.sin(elev.rotationY)
    const nz = Math.cos(elev.rotationY)
    const hw = elev.width / 2
    const hd = elev.depth / 2
    const pts: PlanPoint[] = [
      { x: elev.x - ux * hw - nx * hd, z: elev.z - uz * hw - nz * hd },
      { x: elev.x + ux * hw - nx * hd, z: elev.z + uz * hw - nz * hd },
      { x: elev.x + ux * hw + nx * hd, z: elev.z + uz * hw + nz * hd },
      { x: elev.x - ux * hw + nx * hd, z: elev.z - uz * hw + nz * hd },
    ]
    drawPolygon(pts, 'rgba(239, 68, 68, 0.16)', '#ef4444', 1.4)
    const s0 = toScreen(pts[0])
    const s1 = toScreen(pts[1])
    const s2 = toScreen(pts[2])
    const s3 = toScreen(pts[3])
    ctx!.strokeStyle = 'rgba(248, 113, 113, 0.78)'
    ctx!.lineWidth = 1.1
    ctx!.beginPath()
    ctx!.moveTo(s0[0], s0[1]); ctx!.lineTo(s2[0], s2[1])
    ctx!.moveTo(s1[0], s1[1]); ctx!.lineTo(s3[0], s3[1])
    ctx!.stroke()
    if (scale >= 14) {
      const [cx, cy] = toScreen({ x: elev.x, z: elev.z })
      ctx!.fillStyle = '#fca5a5'
      ctx!.font = '600 9px system-ui, sans-serif'
      ctx!.textAlign = 'center'
      ctx!.fillText('电梯禁行', cx, cy + 3)
      ctx!.textAlign = 'left'
    }
  })

  // 5. Walls (render exact per-wall footprints and skip disabled walls)
  if (p.walls.length) {
    p.walls.forEach((wall) => {
      if (wall.disabled || wall.status === 'disabled') return
      if (wall.polygon.length < 3) return
      drawPolygon(wall.polygon, wall.isOuter ? '#2c526b' : '#3f6d8c', '#6493b8', 0.6)
    })
  } else {
    p.wallPolygons.forEach((poly) => {
      drawPolygon(poly, '#335978', '#6493b8', 0.9)
    })
  }

  // 6. Windows (normal blue vs breakable orange dashed)
  p.windows.forEach((win) => {
    const escapable = escapableWindowSet.value.has(win.id)
    drawBox(
      win.x,
      win.z,
      win.width,
      escapable ? 0.26 : 0.18,
      win.rotationY,
      escapable ? 'rgba(251, 146, 60, 0.88)' : 'rgba(56, 189, 248, 0.55)',
      escapable ? '#fed7aa' : '#38bdf8',
      escapable ? 1.8 : 1,
    )
    if (escapable && scale >= 12) {
      const [sx, sy] = toScreen({ x: win.x, z: win.z })
      ctx!.fillStyle = '#fdba74'
      ctx!.font = '600 10px ui-monospace, SFMono-Regular, Menlo, monospace'
      ctx!.textAlign = 'center'
      ctx!.fillText(`${win.id} 破窗`, sx, sy - 9)
      ctx!.textAlign = 'left'
    }
  })

  // 7. Doors (with exit highlight, burning status, burn-through & congestion halo)
  const burningMap = new Map((frame?.burningDoors ?? []).map((b) => [b.id, b]))
  p.doors.forEach((door) => {
    const role = door.doorRole ?? (door.isExit ? 'building_exit' : 'room_door')
    const burnInfo = burningMap.get(door.id)
    const isBlocked = blockedDoorSet.value.has(door.id) || role === 'elevator_door' || Boolean(door.disabled) || door.status === 'disabled'
    const isBurning = Boolean(burnInfo)
    let fill = '#60a5fa'
    let stroke = '#bfdbfe'
    if (burnInfo?.burnedThrough) {
      fill = '#991b1b'
      stroke = '#fca5a5'
    } else if (isBurning) {
      fill = '#f97316'
      stroke = '#fef08a'
    } else if (isBlocked) {
      fill = '#dc2626'
      stroke = '#fecaca'
    } else if (door.isExit) {
      fill = '#10b981'
      stroke = '#a7f3d0'
    }
    drawBox(door.x, door.z, door.width, 0.24, door.rotationY, fill, stroke, isBurning ? 1.8 : 1.2)
    const [sx, sy] = toScreen({ x: door.x, z: door.z })

    // Queue congestion halo around active exit doors when >= 3 agents crowd nearby
    if (door.isExit && !isBlocked && !isBurning && frame) {
      const queuedNear = frame.agents.filter(
        ([, ax, az, st]) => st !== 3 && st !== 4 && Math.hypot(ax - door.x, az - door.z) <= 1.45,
      ).length
      if (queuedNear >= 3) {
        ctx!.save()
        ctx!.strokeStyle = 'rgba(251, 191, 36, 0.72)'
        ctx!.fillStyle = 'rgba(251, 191, 36, 0.14)'
        ctx!.lineWidth = 1.6
        ctx!.beginPath()
        ctx!.arc(sx, sy, Math.max(14, scale * 0.8), 0, Math.PI * 2)
        ctx!.fill()
        ctx!.stroke()
        ctx!.restore()
      }
    }

    if (isBurning && burnInfo) {
      ctx!.save()
      ctx!.strokeStyle = burnInfo.burnedThrough ? '#ef4444' : '#fde047'
      ctx!.lineWidth = 2.2
      ctx!.beginPath()
      ctx!.arc(sx, sy, 10, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * Math.min(1, burnInfo.progress))
      ctx!.stroke()
      ctx!.restore()
    } else if (isBlocked) {
      ctx!.strokeStyle = '#fef2f2'
      ctx!.lineWidth = 1.6
      ctx!.beginPath()
      ctx!.moveTo(sx - 5, sy - 5); ctx!.lineTo(sx + 5, sy + 5)
      ctx!.moveTo(sx + 5, sy - 5); ctx!.lineTo(sx - 5, sy + 5)
      ctx!.stroke()
    }
    if (scale >= 14 && (door.isExit || isBlocked || isBurning)) {
      ctx!.fillStyle = burnInfo?.burnedThrough ? '#fca5a5' : isBurning ? '#fde047' : isBlocked ? '#fecaca' : '#6ee7b7'
      ctx!.font = '600 10px ui-monospace, SFMono-Regular, Menlo, monospace'
      ctx!.textAlign = 'center'
      const tag = burnInfo?.burnedThrough
        ? `${door.id} 烧穿`
        : isBurning
          ? `${door.id} 燃${Math.round((burnInfo?.progress ?? 0) * 100)}%`
          : isBlocked
            ? `${door.id} 封`
            : `${door.id} 出口`
      ctx!.fillText(tag, sx, sy - 10)
      ctx!.textAlign = 'left'
    }
  })

  // 8. Room labels
  if (scale >= 11) {
    ctx.font = '11px system-ui, sans-serif'
    ctx.textAlign = 'center'
    p.rooms.forEach((room) => {
      const c = room.centroid ?? { x: room.polygon[0]?.x ?? 0, z: room.polygon[0]?.z ?? 0 }
      const [sx, sy] = toScreen(c)
      ctx!.fillStyle = 'rgba(203, 213, 225, 0.65)'
      ctx!.fillText(room.label, sx, sy)
    })
    ctx.textAlign = 'left'
  }

  // 8b. Selected agent breadcrumb trail across previous frames
  if (props.selectedAgentId && props.frames.length) {
    const endIdx = Math.min(props.frames.length - 1, Math.max(0, props.currentFrameIndex))
    const trailPts: Array<[number, number]> = []
    for (let i = 0; i <= endIdx; i++) {
      const found = props.frames[i]?.agents.find(([aid]) => aid === props.selectedAgentId)
      if (found) {
        trailPts.push(toScreen({ x: found[1], z: found[2] }))
      }
    }
    if (trailPts.length >= 2) {
      ctx!.save()
      ctx!.strokeStyle = '#38bdf8'
      ctx!.lineWidth = 2
      ctx!.setLineDash([4, 3])
      ctx!.beginPath()
      trailPts.forEach(([tx, ty], i) => {
        if (i === 0) ctx!.moveTo(tx, ty)
        else ctx!.lineTo(tx, ty)
      })
      ctx!.stroke()
      ctx!.restore()
    }
  }

  // 9. Occupants (60fps interpolated live frame agents OR initial pre-run setup)
  if (props.crowdRenderMode !== 'flow-density') {
    const r = Math.max(3.5, Math.min(6.5, scale * 0.19))
    if (frame) {
      const nextMap = new Map((props.nextFrame?.agents ?? []).map((a) => [a[0], a]))
      const alpha = Math.max(0, Math.min(1, props.interpAlpha))
      frame.agents.forEach(([aid, wx, wz, state, fedPct = 0, breakPct = 0]) => {
        if (state === 3) return // evacuated
        const nextTuple = nextMap.get(aid)
        let drawX = wx
        let drawZ = wz
        let dirX = 0
        let dirZ = 0
        if (nextTuple && nextTuple[3] !== 3 && alpha > 0) {
          drawX = wx + (nextTuple[1] - wx) * alpha
          drawZ = wz + (nextTuple[2] - wz) * alpha
        }
        if (nextTuple) {
          const ddx = nextTuple[1] - wx
          const ddz = nextTuple[2] - wz
          const norm = Math.hypot(ddx, ddz)
          if (norm > 0.04) {
            dirX = ddx / norm
            dirZ = ddz / norm
          }
        }

        const [sx, sy] = toScreen({ x: drawX, z: drawZ })
        const isSelected = aid === props.selectedAgentId
        let fill = '#38bdf8' // waiting
        let ring = '#e0f2fe'
        if (state === 1) { fill = '#2dd4bf'; ring = '#ccfbf1' }
        else if (state === 2) { fill = '#fbbf24'; ring = '#fef3c7' }
        else if (state === 5) { fill = '#fb923c'; ring = '#ffedd5' }
        else if (state === 4) { fill = '#ef4444'; ring = '#fee2e2' }
        if (fedPct >= 45 && state !== 4) ring = '#f87171'

        if (isSelected) {
          ctx!.strokeStyle = '#facc15'
          ctx!.lineWidth = 2
          ctx!.beginPath()
          ctx!.arc(sx, sy, r + 4.5, 0, Math.PI * 2)
          ctx!.stroke()
        }

        ctx!.fillStyle = fill
        ctx!.strokeStyle = ring
        ctx!.lineWidth = 1.2
        ctx!.beginPath()
        ctx!.arc(sx, sy, r, 0, Math.PI * 2)
        ctx!.fill()
        ctx!.stroke()

        // Break-window circular progress ring
        if (state === 5 && breakPct > 0) {
          ctx!.strokeStyle = '#fff7ed'
          ctx!.lineWidth = 2.2
          ctx!.beginPath()
          ctx!.arc(sx, sy, r + 3.2, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * (breakPct / 100))
          ctx!.stroke()
        }

        // Direction chevron for moving occupants
        if ((state === 1 || state === 2) && (Math.abs(dirX) + Math.abs(dirZ) > 0.1) && r >= 4) {
          const tipX = sx + dirX * (r + 3.5)
          const tipY = sy + dirZ * (r + 3.5)
          ctx!.fillStyle = ring
          ctx!.beginPath()
          ctx!.arc(tipX, tipY, 1.5, 0, Math.PI * 2)
          ctx!.fill()
        }
      })
    } else {
      props.occupants.forEach((occ) => {
        const [sx, sy] = toScreen({ x: occ.x, z: occ.z })
        const isManual = occ.source === 'manual'
        const isSlow = occ.profile === 'slow'
        ctx!.fillStyle = isManual ? '#c084fc' : isSlow ? '#fbbf24' : '#38bdf8'
        ctx!.strokeStyle = isManual ? '#f5d0fe' : '#e0f2fe'
        ctx!.lineWidth = isManual ? 1.8 : 1.1
        ctx!.beginPath()
        ctx!.arc(sx, sy, isManual ? r + 1.1 : r, 0, Math.PI * 2)
        ctx!.fill()
        ctx!.stroke()
      })
    }
  }

  // 10. Fire Origin Marker
  if (props.fireOrigin) {
    const [fx, fy] = toScreen(props.fireOrigin)
    const pulseR = frame ? Math.min(28, 12 + frame.fireRadiusM * 2.2) : 14
    const glow = ctx.createRadialGradient(fx, fy, 2, fx, fy, pulseR * 1.8)
    glow.addColorStop(0, 'rgba(239, 68, 68, 0.85)')
    glow.addColorStop(0.55, 'rgba(249, 115, 22, 0.35)')
    glow.addColorStop(1, 'rgba(239, 68, 68, 0)')
    ctx.fillStyle = glow
    ctx.beginPath()
    ctx.arc(fx, fy, pulseR * 1.8, 0, Math.PI * 2)
    ctx.fill()

    ctx.fillStyle = '#ef4444'
    ctx.strokeStyle = '#fef08a'
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.arc(fx, fy, 7, 0, Math.PI * 2)
    ctx.fill()
    ctx.stroke()

    ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace'
    const tag = frame ? `起火点 · ${Math.round(frame.hrrKw)} kW` : '起火点'
    const tw = ctx.measureText(tag).width
    ctx.fillStyle = 'rgba(127, 29, 29, 0.92)'
    ctx.strokeStyle = '#f87171'
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.roundRect(fx - tw / 2 - 6, fy - 27, tw + 12, 16, 4)
    ctx.fill()
    ctx.stroke()
    ctx.fillStyle = '#fef2f2'
    ctx.fillText(tag, fx - tw / 2, fy - 15.5)
  }

  // 11. Live rubber-band box preview when drawing quick combustible zone
  if (drawingBox && drawStartWorld && drawCurrentWorld && props.toolMode === 'draw-combustible') {
    const preset = getCombustiblePreset(props.drawCombustibleTag)
    const cx = (drawStartWorld.x + drawCurrentWorld.x) / 2
    const cz = (drawStartWorld.z + drawCurrentWorld.z) / 2
    const bw = Math.abs(drawCurrentWorld.x - drawStartWorld.x)
    const bd = Math.abs(drawCurrentWorld.z - drawStartWorld.z)
    if (bw > 0.05 && bd > 0.05) {
      ctx.save()
      ctx.setLineDash([5, 4])
      drawBox(cx, cz, bw, bd, 0, preset.fillAlpha, preset.color, 2)
      ctx.restore()
    }
  }
}

let drawingBox = false
let drawStartWorld: PlanPoint | null = null
let drawCurrentWorld: PlanPoint | null = null

const handleCanvasClick = (world: PlanPoint, isRightClick = false): void => {
  const p = props.plan
  if (!p) return

  if (props.toolMode === 'draw-combustible' && isRightClick) {
    const list = props.combustibles.length ? props.combustibles : (p.combustibles ?? [])
    const hit = list.find((z) => Math.abs(world.x - z.x) <= z.width / 2 + 0.15 && Math.abs(world.z - z.z) <= z.depth / 2 + 0.15)
    if (hit) emit('remove-combustible', hit.id)
    return
  }

  if (props.toolMode === 'pan' && !isRightClick && props.currentFrame) {
    const hitRadius = Math.max(0.55, 14 / Math.max(scale, 1))
    let bestId: string | null = null
    let bestD = Infinity
    for (const [aid, ax, az, state] of props.currentFrame.agents) {
      if (state === 3) continue
      const d = Math.hypot(ax - world.x, az - world.z)
      if (d <= hitRadius && d < bestD) {
        bestD = d
        bestId = aid
      }
    }
    emit('select-agent', bestId)
    return
  }

  if (isRightClick || props.toolMode === 'add-person') {
    // Click near an existing person to remove, otherwise add (when left click in add-person mode)
    const hitRadius = Math.max(0.45, 12 / Math.max(scale, 1))
    let nearest: SimOccupantItem | null = null
    let bestD = Infinity
    for (const occ of props.occupants) {
      const d = Math.hypot(occ.x - world.x, occ.z - world.z)
      if (d <= hitRadius && d < bestD) {
        bestD = d
        nearest = occ
      }
    }
    if (nearest) {
      emit('remove-person', nearest.id)
      return
    }
    if (!isRightClick) {
      emit('add-person', world)
    }
    return
  }

  if (props.toolMode === 'fire') {
    emit('set-fire', world)
    return
  }

  if (props.toolMode === 'toggle-portal') {
    const threshold = Math.max(0.65, 16 / Math.max(scale, 1))
    let bestDoor: PlanDoorElement | null = null
    let bestDoorD = Infinity
    for (const door of p.doors) {
      const d = Math.hypot(door.x - world.x, door.z - world.z)
      if (d <= Math.max(door.width * 0.7, threshold) && d < bestDoorD) {
        bestDoorD = d
        bestDoor = door
      }
    }
    if (bestDoor) {
      emit('toggle-door', bestDoor.id)
      return
    }

    let bestWin: PlanWindowElement | null = null
    let bestWinD = Infinity
    for (const win of p.windows) {
      const d = Math.hypot(win.x - world.x, win.z - world.z)
      if (d <= Math.max(win.width * 0.7, threshold) && d < bestWinD) {
        bestWinD = d
        bestWin = win
      }
    }
    if (bestWin) {
      emit('toggle-window', bestWin.id)
    }
  }
}

const onPointerDown = (event: PointerEvent): void => {
  if (props.toolMode === 'draw-combustible' && event.button === 0 && canvas.value) {
    const rect = canvas.value.getBoundingClientRect()
    const world = screenToWorld(event.clientX - rect.left, event.clientY - rect.top)
    if (world) {
      drawingBox = true
      drawStartWorld = world
      drawCurrentWorld = world
      canvas.value.setPointerCapture(event.pointerId)
      return
    }
  }
  if (event.button !== 0) return
  dragging = true
  dragMoved = false
  dragStart = { x: event.clientX, y: event.clientY, offsetX, offsetY }
  canvas.value?.setPointerCapture(event.pointerId)
}

const onPointerMove = (event: PointerEvent): void => {
  const el = canvas.value
  if (!el) return
  const rect = el.getBoundingClientRect()
  const world = screenToWorld(event.clientX - rect.left, event.clientY - rect.top)
  if (drawingBox && world) {
    drawCurrentWorld = world
    emit('hover', world)
    draw()
    return
  }
  if (dragging) {
    const dx = event.clientX - dragStart.x
    const dy = event.clientY - dragStart.y
    if (Math.hypot(dx, dy) > 4) dragMoved = true
    if (dragMoved) {
      offsetX = dragStart.offsetX + dx
      offsetY = dragStart.offsetY + dy
      draw()
    }
    return
  }
  emit('hover', world)
}

const onPointerUp = (event: PointerEvent): void => {
  if (drawingBox && drawStartWorld && drawCurrentWorld) {
    const bw = Math.abs(drawCurrentWorld.x - drawStartWorld.x)
    const bd = Math.abs(drawCurrentWorld.z - drawStartWorld.z)
    const cx = (drawStartWorld.x + drawCurrentWorld.x) / 2
    const cz = (drawStartWorld.z + drawCurrentWorld.z) / 2
    drawingBox = false
    drawStartWorld = null
    drawCurrentWorld = null
    canvas.value?.releasePointerCapture(event.pointerId)
    if (bw >= 0.35 && bd >= 0.35) {
      emit('add-combustible', { x: cx, z: cz, width: bw, depth: bd, tag: props.drawCombustibleTag })
    }
    draw()
    return
  }
  if (dragging && !dragMoved && canvas.value) {
    const rect = canvas.value.getBoundingClientRect()
    const world = screenToWorld(event.clientX - rect.left, event.clientY - rect.top)
    if (world) handleCanvasClick(world, false)
  }
  dragging = false
  canvas.value?.releasePointerCapture(event.pointerId)
}

const onContextMenu = (event: MouseEvent): void => {
  event.preventDefault()
  if (!canvas.value) return
  const rect = canvas.value.getBoundingClientRect()
  const world = screenToWorld(event.clientX - rect.left, event.clientY - rect.top)
  if (world) handleCanvasClick(world, true)
}

const onWheel = (event: WheelEvent): void => {
  if (!props.plan || !canvas.value) return
  event.preventDefault()
  const rect = canvas.value.getBoundingClientRect()
  const cx = event.clientX - rect.left
  const cy = event.clientY - rect.top
  const world = screenToWorld(cx, cy)
  if (!world) return
  const factor = event.deltaY < 0 ? 1.12 : 1 / 1.12
  scale = Math.max(fitScale * 0.35, Math.min(scale * factor, fitScale * 30))
  offsetX = cx - (world.x - props.plan.bounds.minX) * scale
  offsetY = cy - (world.z - props.plan.bounds.minZ) * scale
  emitZoom()
  draw()
}

const resize = (): void => {
  if (!host.value || !canvas.value) return
  const rect = host.value.getBoundingClientRect()
  cssWidth = Math.max(200, Math.floor(rect.width))
  cssHeight = Math.max(200, Math.floor(rect.height))
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  canvas.value.width = Math.floor(cssWidth * dpr)
  canvas.value.height = Math.floor(cssHeight * dpr)
  ctx = canvas.value.getContext('2d')
  if (ctx) ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  if (fitScale <= 0 || scale === 1) fitView()
  else draw()
}

watch(() => props.plan, () => fitView())
watch(
  () => [
    props.fireOrigin,
    props.occupants,
    props.combustibles,
    props.currentFrame,
    props.nextFrame,
    props.interpAlpha,
    props.selectedAgentId,
    props.crowdRenderMode,
    props.blockedDoorIds,
    props.escapableWindowIds,
    props.showSmoke,
    props.flowVectors,
    props.densityHotspots,
  ],
  () => draw(),
  { deep: true },
)

onMounted(() => {
  resize()
  if (host.value) {
    resizeObserver = new ResizeObserver(() => resize())
    resizeObserver.observe(host.value)
  }
})

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
})
</script>

<template>
  <div ref="host" class="sim-canvas-host" :class="`cursor-${toolMode}`">
    <canvas
      ref="canvas"
      @pointerdown="onPointerDown"
      @pointermove="onPointerMove"
      @pointerup="onPointerUp"
      @contextmenu="onContextMenu"
      @wheel="onWheel"
    />
  </div>
</template>

<style scoped>
.sim-canvas-host { width: 100%; height: 100%; position: relative; overflow: hidden; }
.sim-canvas-host canvas { display: block; width: 100%; height: 100%; touch-action: none; }
.sim-canvas-host.cursor-fire canvas { cursor: crosshair; }
.sim-canvas-host.cursor-draw-combustible canvas { cursor: crosshair; }
.sim-canvas-host.cursor-add-person canvas { cursor: cell; }
.sim-canvas-host.cursor-toggle-portal canvas { cursor: pointer; }
.sim-canvas-host.cursor-pan canvas { cursor: grab; }
</style>

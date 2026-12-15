<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type {
  BuildingModel,
  CombustibleTag,
  DoorRole,
  PlanCombustibleZone,
  PlanData,
  PlanDoorElement,
  PlanPoint,
  PlanRoomElement,
  PlanWallElement,
  PlanWindowElement,
} from '../types/building-model'
import { isSemanticModelV2 } from '../types/building-model'
import { getCombustiblePreset } from '../utils/combustible-tags'
import { evaluateWindowEscape } from '../utils/window-eligibility'
import {
  applyWallOrthoAssist,
  buildWallPolygon,
  getWallEndpoints,
  hitTestWall,
  snapWallPoint,
  type WallSnapResult,
} from '../utils/wall-editor'

const props = withDefaults(defineProps<{
  model?: BuildingModel | null
  showRaw?: boolean
  showFurnitureRef?: boolean
  showCombustibles?: boolean
  showWalls?: boolean
  showRooms?: boolean
  showDoors?: boolean
  showOpenings?: boolean
  showWindows?: boolean
  showElevators?: boolean
  showStairs?: boolean
  selectedDoorId?: string | null
  selectedWindowId?: string | null
  selectedRoomId?: number | null
  selectedZoneId?: string | null
  selectedWallId?: string | null
  drawTagMode?: CombustibleTag | null
  wallDrawMode?: boolean
  drawWallThickness?: number
  focusCategory?: 'all' | 'doors' | 'windows' | 'walls' | 'zones' | 'rooms' | 'layers'
}>(), {
  model: null,
  showRaw: true,
  showFurnitureRef: false,
  showCombustibles: true,
  showWalls: true,
  showRooms: true,
  showDoors: true,
  showOpenings: true,
  showWindows: true,
  showElevators: true,
  showStairs: true,
  selectedDoorId: null,
  selectedWindowId: null,
  selectedRoomId: null,
  selectedZoneId: null,
  selectedWallId: null,
  drawTagMode: null,
  wallDrawMode: false,
  drawWallThickness: 0.2,
  focusCategory: 'all',
})

const emit = defineEmits<{
  (event: 'hover', payload: PlanPoint | null): void
  (event: 'select-door', doorId: string | null): void
  (event: 'select-window', windowId: string | null): void
  (event: 'select-room', roomId: number | null): void
  (event: 'select-zone', zoneId: string | null): void
  (event: 'select-wall', wallId: string | null): void
  (event: 'add-zone', payload: { x: number; z: number; width: number; depth: number; tag: CombustibleTag }): void
  (event: 'add-wall', payload: { start: PlanPoint; end: PlanPoint }): void
  (event: 'zoom-change', percent: number): void
}>()

const COLORS = {
  background: '#ffffff',
  gridFine: '#f1f5f9',
  gridCoarse: '#e2e8f0',
  roomFill: '#eef4f9',
  roomSelectedFill: 'rgba(37, 99, 235, 0.14)',
  roomStroke: '#dbe7f1',
  roomSelectedStroke: '#2563eb',
  roomLabel: '#475569',
  raw: '#cbd5e1',
  wallInner: '#3f6d8c',
  wallOuter: '#2c526b',
  stairExitFill: '#10b981',
  stairExitStroke: '#065f46',
  buildingExitFill: '#22c55e',
  buildingExitStroke: '#15803d',
  roomDoorFill: '#f59e0b',
  roomDoorStroke: '#b45309',
  elevatorDoorFill: '#fbbf24',
  elevatorDoorStroke: '#92400e',
  passageFill: '#94a3b8',
  passageStroke: '#475569',
  window: '#7dd3fc',
  opening: '#f59e0b',
  scaleBar: '#475569',
  hint: '#94a3b8',
}

const host = ref<HTMLDivElement>()
const canvas = ref<HTMLCanvasElement>()
const hover = ref<PlanPoint | null>(null)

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

const semantic = computed(() => {
  const value = props.model?.semantic
  return value && isSemanticModelV2(value) ? value : null
})
const plan = computed<PlanData | null>(() => semantic.value?.plan ?? null)

const rawLines = computed<Array<[PlanPoint, PlanPoint]>>(() => {
  const model = props.model
  const currentPlan = plan.value
  const value = semantic.value
  if (!model || !currentPlan || !value) return []
  const ratio = value.source.scaleToMeters
  if (!ratio) return []
  const rawBounds = model.canvas.rawBounds
  if (rawBounds && rawBounds.scale > 0) {
    const toPlanExact = (px: number, py: number): PlanPoint => {
      const dxfX = rawBounds.minX + px / rawBounds.scale
      const dxfY = rawBounds.maxY - py / rawBounds.scale
      return { x: dxfX * ratio, z: -dxfY * ratio }
    }
    return model.segments.map((segment) => [toPlanExact(segment.start.x, segment.start.y), toPlanExact(segment.end.x, segment.end.y)])
  }
  const bounds = currentPlan.bounds
  const dxfMinX = bounds.minX / ratio
  const dxfMaxY = -bounds.minZ / ratio
  const spanX = (bounds.maxX - bounds.minX) / ratio
  const spanY = (bounds.maxZ - bounds.minZ) / ratio
  const canvasWidth = Math.max(model.canvas.width, 1)
  const canvasHeight = Math.max(model.canvas.height, 1)
  const toPlan = (px: number, py: number): PlanPoint => ({
    x: (dxfMinX + (px * spanX) / canvasWidth) * ratio,
    z: -((dxfMaxY - (py * spanY) / canvasHeight) * ratio),
  })
  return model.segments.map((segment) => [toPlan(segment.start.x, segment.start.y), toPlan(segment.end.x, segment.end.y)])
})

const toScreen = (point: PlanPoint): [number, number] => {
  const bounds = plan.value?.bounds
  if (!bounds) return [0, 0]
  return [offsetX + (point.x - bounds.minX) * scale, offsetY + (point.z - bounds.minZ) * scale]
}

const screenToWorld = (px: number, py: number): PlanPoint | null => {
  const bounds = plan.value?.bounds
  if (!bounds) return null
  return { x: (px - offsetX) / scale + bounds.minX, z: (py - offsetY) / scale + bounds.minZ }
}

const emitZoom = () => {
  if (fitScale > 0) emit('zoom-change', Math.round((scale / fitScale) * 100))
}

const resizeCanvas = (): void => {
  const element = host.value
  const target = canvas.value
  if (!element || !target) return
  const rect = element.getBoundingClientRect()
  cssWidth = Math.max(rect.width, 1)
  cssHeight = Math.max(rect.height, 1)
  const ratio = Math.min(window.devicePixelRatio || 1, 2)
  target.width = Math.round(cssWidth * ratio)
  target.height = Math.round(cssHeight * ratio)
  target.style.width = `${cssWidth}px`
  target.style.height = `${cssHeight}px`
  ctx = target.getContext('2d')
  if (ctx) ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
  draw()
}

const fitView = (): void => {
  const currentPlan = plan.value
  if (!currentPlan || !cssWidth || !cssHeight) return
  const bounds = currentPlan.bounds
  const spanX = Math.max(bounds.maxX - bounds.minX, 0.1)
  const spanZ = Math.max(bounds.maxZ - bounds.minZ, 0.1)
  fitScale = Math.min((cssWidth * 0.9) / spanX, (cssHeight * 0.9) / spanZ)
  scale = fitScale
  offsetX = (cssWidth - spanX * scale) / 2
  offsetY = (cssHeight - spanZ * scale) / 2
  emitZoom()
  draw()
}

const zoomBy = (factor: number): void => {
  if (!plan.value || !cssWidth || !cssHeight) return
  const cx = cssWidth / 2
  const cy = cssHeight / 2
  const world = screenToWorld(cx, cy)
  if (!world) return
  const bounds = plan.value.bounds
  scale = Math.max(fitScale * 0.25, Math.min(scale * factor, fitScale * 40))
  offsetX = cx - (world.x - bounds.minX) * scale
  offsetY = cy - (world.z - bounds.minZ) * scale
  emitZoom()
  draw()
}

const zoomIn = (): void => zoomBy(1.25)
const zoomOut = (): void => zoomBy(1 / 1.25)

const focusPoint = (x: number, z: number): void => {
  const bounds = plan.value?.bounds
  if (!bounds || !cssWidth || !cssHeight) return
  const minComfortScale = Math.max(scale, fitScale * 1.6)
  scale = Math.min(minComfortScale, fitScale * 8)
  offsetX = cssWidth / 2 - (x - bounds.minX) * scale
  offsetY = cssHeight / 2 - (z - bounds.minZ) * scale
  emitZoom()
  draw()
}

const drawPolygon = (points: PlanPoint[], fill: string, stroke?: string, lineWidth = 1): void => {
  if (!ctx || points.length < 3) return
  ctx.beginPath()
  points.forEach((point, index) => {
    const [x, y] = toScreen(point)
    if (index === 0) ctx?.moveTo(x, y)
    else ctx?.lineTo(x, y)
  })
  ctx.closePath()
  ctx.fillStyle = fill
  ctx.fill()
  if (stroke) {
    ctx.strokeStyle = stroke
    ctx.lineWidth = lineWidth
    ctx.stroke()
  }
}

const drawBox = (
  centerX: number,
  centerZ: number,
  width: number,
  depth: number,
  rotationY: number,
  fill: string,
  stroke?: string,
  lineWidth = 1,
): void => {
  const ux = Math.cos(rotationY)
  const uz = -Math.sin(rotationY)
  const nx = Math.sin(rotationY)
  const nz = Math.cos(rotationY)
  const halfWidth = width / 2
  const halfDepth = depth / 2
  const points: PlanPoint[] = [
    { x: centerX - ux * halfWidth - nx * halfDepth, z: centerZ - uz * halfWidth - nz * halfDepth },
    { x: centerX + ux * halfWidth - nx * halfDepth, z: centerZ + uz * halfWidth - nz * halfDepth },
    { x: centerX + ux * halfWidth + nx * halfDepth, z: centerZ + uz * halfWidth + nz * halfDepth },
    { x: centerX - ux * halfWidth + nx * halfDepth, z: centerZ - uz * halfWidth + nz * halfDepth },
  ]
  drawPolygon(points, fill, stroke, lineWidth)
}

const doorPalette = (door: PlanDoorElement): { fill: string; stroke: string; badge: string } => {
  if (door.disabled || door.status === 'disabled') {
    return { fill: '#cbd5e1', stroke: '#64748b', badge: '已停用' }
  }
  const role: DoorRole = door.doorRole ?? (door.isExit ? 'building_exit' : 'room_door')
  if (role === 'stair_exit') return { fill: COLORS.stairExitFill, stroke: COLORS.stairExitStroke, badge: '楼梯出口' }
  if (role === 'building_exit') return { fill: COLORS.buildingExitFill, stroke: COLORS.buildingExitStroke, badge: '安全出口' }
  if (role === 'elevator_door') return { fill: COLORS.elevatorDoorFill, stroke: COLORS.elevatorDoorStroke, badge: '电梯门' }
  if (role === 'passage') return { fill: COLORS.passageFill, stroke: COLORS.passageStroke, badge: '通道门' }
  return { fill: COLORS.roomDoorFill, stroke: COLORS.roomDoorStroke, badge: '房间门' }
}

const drawGrid = (): void => {
  if (!ctx || !plan.value) return
  const bounds = plan.value.bounds
  const step = scale >= 22 ? 1 : scale >= 8 ? 5 : 20
  ctx.lineWidth = 1
  for (let x = Math.ceil(bounds.minX / step) * step; x <= bounds.maxX; x += step) {
    const [screenX] = toScreen({ x, z: bounds.minZ })
    ctx.strokeStyle = step === 1 ? COLORS.gridFine : COLORS.gridCoarse
    ctx.beginPath()
    ctx.moveTo(screenX, 0)
    ctx.lineTo(screenX, cssHeight)
    ctx.stroke()
  }
  for (let z = Math.ceil(bounds.minZ / step) * step; z <= bounds.maxZ; z += step) {
    const [, screenY] = toScreen({ x: bounds.minX, z })
    ctx.strokeStyle = step === 1 ? COLORS.gridFine : COLORS.gridCoarse
    ctx.beginPath()
    ctx.moveTo(0, screenY)
    ctx.lineTo(cssWidth, screenY)
    ctx.stroke()
  }
}

const drawScaleBar = (): void => {
  if (!ctx) return
  const candidates = [1, 2, 5, 10, 20, 50, 100, 200]
  const length = candidates.find((value) => value * scale >= 60 && value * scale <= 200) ?? candidates[candidates.length - 1]
  const pixels = length * scale
  const x = 18
  const y = cssHeight - 22
  ctx.strokeStyle = COLORS.scaleBar
  ctx.fillStyle = COLORS.scaleBar
  ctx.lineWidth = 1.5
  ctx.beginPath()
  ctx.moveTo(x, y)
  ctx.lineTo(x + pixels, y)
  ctx.moveTo(x, y - 4)
  ctx.lineTo(x, y + 4)
  ctx.moveTo(x + pixels, y - 4)
  ctx.lineTo(x + pixels, y + 4)
  ctx.stroke()
  ctx.font = '11px ui-monospace, SFMono-Regular, Menlo, monospace'
  ctx.fillText(`${length} m`, x + pixels + 8, y + 4)
}

const draw = (): void => {
  if (!ctx) return
  ctx.clearRect(0, 0, cssWidth, cssHeight)
  ctx.fillStyle = COLORS.background
  ctx.fillRect(0, 0, cssWidth, cssHeight)

  const currentPlan = plan.value
  if (!currentPlan) {
    ctx.fillStyle = COLORS.hint
    ctx.font = '13px system-ui, sans-serif'
    ctx.textAlign = 'center'
    ctx.fillText('暂无平面数据，请先在“AI 图纸解析”页上传 DXF 并完成识别', cssWidth / 2, cssHeight / 2)
    ctx.textAlign = 'left'
    return
  }

  drawGrid()

  const selectedDoor = currentPlan.doors.find((door) => door.id === props.selectedDoorId) ?? null
  const linkedRoomIds = new Set<number>(selectedDoor?.connectedRoomIds ?? [])

  if (props.showRooms) {
    currentPlan.rooms.forEach((room) => {
      const isSelected = (room.id !== undefined && room.id === props.selectedRoomId) || (room.id !== undefined && linkedRoomIds.has(room.id))
      drawPolygon(
        room.polygon,
        isSelected ? COLORS.roomSelectedFill : COLORS.roomFill,
        isSelected ? COLORS.roomSelectedStroke : COLORS.roomStroke,
        isSelected ? 1.8 : 1,
      )
    })
  }

  if (props.showRaw) {
    ctx.save()
    ctx.globalAlpha = props.focusCategory === 'doors' || props.focusCategory === 'windows' ? 0.35 : 0.85
    ctx.strokeStyle = COLORS.raw
    ctx.lineWidth = 1
    rawLines.value.forEach(([start, end]) => {
      const [x1, y1] = toScreen(start)
      const [x2, y2] = toScreen(end)
      ctx?.beginPath()
      ctx?.moveTo(x1, y1)
      ctx?.lineTo(x2, y2)
      ctx?.stroke()
    })
    ctx.restore()
  }

  // Faint CAD furniture reference underlay (only shown when explicitly enabled)
  if (props.showFurnitureRef && semantic.value?.furniture?.length) {
    ctx.save()
    ctx.globalAlpha = 0.24
    semantic.value.furniture.forEach((item) => {
      const w = Math.min(3.5, Math.max(0.15, item.dimensions?.width ?? 0.5))
      const d = Math.min(3.5, Math.max(0.15, item.dimensions?.depth ?? 0.5))
      drawBox(item.position.x, item.position.z, w, d, item.rotationY ?? 0, 'rgba(148, 163, 184, 0.2)', '#94a3b8', 0.7)
    })
    ctx.restore()
  }

  if (props.showWalls) {
    const edges = currentPlan.graph?.edges ?? []
    const focusWalls = props.focusCategory === 'walls'
    const dimWalls = props.focusCategory === 'doors' || props.focusCategory === 'windows'
    currentPlan.walls.forEach((wall: PlanWallElement) => {
      if (wall.polygon.length < 3) return
      const isDisabled = Boolean(wall.disabled || wall.status === 'disabled')
      const isSelected = wall.id === props.selectedWallId
      const isManual = wall.source === 'manual'

      if (isDisabled) {
        ctx!.save()
        ctx!.setLineDash([4, 4])
        drawPolygon(wall.polygon, 'rgba(148, 163, 184, 0.18)', isSelected ? '#dc2626' : '#94a3b8', isSelected ? 2.2 : 1)
        ctx!.restore()
        return
      }

      ctx!.globalAlpha = dimWalls
        ? 0.42
        : focusWalls || isManual || isSelected
          ? 0.95
          : 0.58 + 0.42 * Math.max(0, Math.min(1, wall.confidence))

      let fill = isManual
        ? '#0891b2'
        : wall.isOuter
          ? COLORS.wallOuter
          : COLORS.wallInner
      let stroke: string | undefined = isManual ? '#0e7490' : undefined

      if (focusWalls) {
        if (wall.wallMaterial === 'fire_wall') {
          fill = '#dc2626'
          stroke = '#991b1b'
        } else if (isManual) {
          fill = '#0891b2'
          stroke = '#0e7490'
        } else if (wall.isOuter) {
          fill = '#1d4ed8'
          stroke = '#1e3a8a'
        } else {
          fill = '#64748b'
          stroke = '#334155'
        }
      }
      if (isSelected) {
        fill = '#2563eb'
        stroke = '#facc15'
      }

      drawPolygon(wall.polygon, fill, stroke, isSelected ? 2.5 : focusWalls || isManual ? 1.1 : 1)

      if (isSelected) {
        const { start, end } = getWallEndpoints(wall, edges)
        const [sx, sy] = toScreen(start)
        const [ex, ey] = toScreen(end)
        ctx!.save()
        ctx!.strokeStyle = '#ffffff'
        ctx!.setLineDash([4, 3])
        ctx!.lineWidth = 1.4
        ctx!.beginPath()
        ctx!.moveTo(sx, sy)
        ctx!.lineTo(ex, ey)
        ctx!.stroke()
        ctx!.restore()
        for (const pt of [start, end]) {
          const [px, py] = toScreen(pt)
          ctx!.fillStyle = '#ffffff'
          ctx!.strokeStyle = '#1d4ed8'
          ctx!.lineWidth = 2
          ctx!.beginPath()
          ctx!.arc(px, py, 4.5, 0, Math.PI * 2)
          ctx!.fill()
          ctx!.stroke()
        }
      }
    })
    ctx!.globalAlpha = 1
  }

  if (props.showOpenings) {
    const nodeMap = new Map(currentPlan.graph.nodes.map((node) => [node.id, { x: node.x, z: node.z }]))
    ctx.strokeStyle = COLORS.opening
    ctx.lineWidth = 2
    ctx.setLineDash([6, 4])
    currentPlan.graph.openings.forEach((opening) => {
      const start = nodeMap.get(opening.from)
      const end = nodeMap.get(opening.to)
      if (!start || !end) return
      const [x1, y1] = toScreen(start)
      const [x2, y2] = toScreen(end)
      ctx!.beginPath()
      ctx!.moveTo(x1, y1)
      ctx!.lineTo(x2, y2)
      ctx!.stroke()
    })
    ctx.setLineDash([])
  }

  if (props.showWindows) {
    const focusWindows = props.focusCategory === 'windows'
    const floorLv = currentPlan.floorLevel ?? 1
    currentPlan.windows.forEach((win) => {
      const isSelected = win.id === props.selectedWindowId
      const elig = evaluateWindowEscape(win, currentPlan, floorLv)
      const escapable = Boolean(win.usableForEscape && elig.eligible)
      const [sx, sy] = toScreen({ x: win.x, z: win.z })
      if (isSelected || focusWindows) {
        ctx!.fillStyle = escapable
          ? 'rgba(234, 88, 12, 0.22)'
          : elig.eligible
            ? 'rgba(2, 132, 199, 0.18)'
            : 'rgba(100, 116, 139, 0.12)'
        ctx!.strokeStyle = isSelected ? '#c2410c' : escapable ? '#ea580c' : elig.eligible ? '#0284c7' : '#94a3b8'
        ctx!.lineWidth = isSelected ? 2.2 : 1.4
        ctx!.beginPath()
        ctx!.arc(sx, sy, Math.max(isSelected ? 15 : 11, (win.width * scale) * 0.62), 0, Math.PI * 2)
        ctx!.fill()
        ctx!.stroke()
      }
      const fill = escapable
        ? 'rgba(249, 115, 22, 0.88)'
        : elig.eligible
          ? 'rgba(56, 189, 248, 0.78)'
          : 'rgba(148, 163, 184, 0.5)'
      const stroke = isSelected ? '#9a3412' : escapable ? '#c2410c' : elig.eligible ? '#0369a1' : '#64748b'
      drawBox(win.x, win.z, win.width, escapable || focusWindows ? 0.3 : 0.22, win.rotationY, fill, stroke, isSelected ? 2.2 : 1.2)
      drawBox(win.x, win.z, Math.max(0.1, win.width - 0.08), 0.06, win.rotationY, stroke)
      if ((focusWindows && scale >= 7) || ((escapable || isSelected) && scale >= 12)) {
        ctx!.font = '600 10px ui-monospace, SFMono-Regular, Menlo, monospace'
        const label = escapable
          ? `${win.id} 破窗`
          : focusWindows
            ? `${win.id} ${elig.eligible ? '可选' : '锁'}`
            : win.id
        const textWidth = ctx!.measureText(label).width
        ctx!.fillStyle = escapable ? 'rgba(255, 247, 237, 0.96)' : elig.eligible ? 'rgba(240, 249, 255, 0.94)' : 'rgba(241, 245, 249, 0.92)'
        ctx!.strokeStyle = stroke
        ctx!.lineWidth = 1
        ctx!.beginPath()
        ctx!.roundRect(sx - textWidth / 2 - 4, sy - 20, textWidth + 8, 14, 3)
        ctx!.fill()
        ctx!.stroke()
        ctx!.fillStyle = escapable ? '#c2410c' : elig.eligible ? '#0369a1' : '#475569'
        ctx!.fillText(label, sx - textWidth / 2, sy - 9.5)
      }
    })
  }

  if (props.showStairs && currentPlan.stairs?.length) {
    currentPlan.stairs.forEach((stair) => {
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

      const outerCorners = [toWorld(-hw, -hd), toWorld(hw, -hd), toWorld(hw, hd), toWorld(-hw, hd)]
      drawPolygon(outerCorners, 'rgba(16, 185, 129, 0.09)', '#059669', 1.4)

      const drawSeg = (a: PlanPoint, b: PlanPoint, color: string, lineWidth = 1.1) => {
        const [x1, y1] = toScreen(a)
        const [x2, y2] = toScreen(b)
        ctx!.strokeStyle = color
        ctx!.lineWidth = lineWidth
        ctx!.beginPath()
        ctx!.moveTo(x1, y1)
        ctx!.lineTo(x2, y2)
        ctx!.stroke()
      }
      drawSeg(toWorld(-hw, landingZ), toWorld(hw, landingZ), '#059669', 1.3)
      if (stair.flights >= 2) {
        drawSeg(toWorld(-well / 2, landingZ), toWorld(-well / 2, hd), '#047857', 1.3)
        drawSeg(toWorld(well / 2, landingZ), toWorld(well / 2, hd), '#047857', 1.3)
      }

      for (let i = 1; i < runSteps; i += 1) {
        const z = landingZ + i * tread
        if (stair.flights >= 2) {
          drawSeg(toWorld(-hw, z), toWorld(-well / 2, z), '#10b981', 1)
          drawSeg(toWorld(well / 2, z), toWorld(hw, z), '#10b981', 1)
        } else {
          drawSeg(toWorld(-hw, z), toWorld(hw, z), '#10b981', 1)
        }
      }

      if (stair.flights >= 2) {
        const leftMid = -hw / 2 - well / 4
        const rightMid = hw / 2 + well / 4
        const turnZ = -hd + landing * 0.45
        const endZ = hd - 0.14
        const p0 = toScreen(toWorld(leftMid, endZ))
        const p1 = toScreen(toWorld(leftMid, turnZ))
        const p2 = toScreen(toWorld(rightMid, turnZ))
        const p3 = toScreen(toWorld(rightMid, endZ))
        ctx!.strokeStyle = '#047857'
        ctx!.lineWidth = 1.6
        ctx!.beginPath()
        ctx!.moveTo(p0[0], p0[1])
        ctx!.lineTo(p1[0], p1[1])
        ctx!.lineTo(p2[0], p2[1])
        ctx!.lineTo(p3[0], p3[1])
        ctx!.stroke()
      }

      if (scale >= 14) {
        const [cx, cy] = toScreen({ x: stair.x, z: stair.z - hd + landing * 0.48 })
        const label = scale >= 22 ? '疏散楼梯' : '楼梯'
        ctx!.font = '600 10px system-ui, sans-serif'
        const textW = ctx!.measureText(label).width
        const padX = 5
        ctx!.fillStyle = 'rgba(236, 253, 245, 0.94)'
        ctx!.strokeStyle = '#10b981'
        ctx!.lineWidth = 1
        ctx!.beginPath()
        ctx!.roundRect(cx - textW / 2 - padX, cy - 8, textW + padX * 2, 16, 4)
        ctx!.fill()
        ctx!.stroke()
        ctx!.fillStyle = '#065f46'
        ctx!.fillText(label, cx - textW / 2, cy + 3.5)
      }
    })
  }

  if (props.showElevators && currentPlan.elevators?.length) {
    currentPlan.elevators.forEach((elevator) => {
      const ux = Math.cos(elevator.rotationY)
      const uz = -Math.sin(elevator.rotationY)
      const nx = Math.sin(elevator.rotationY)
      const nz = Math.cos(elevator.rotationY)
      const toWorld = (lx: number, lz: number): PlanPoint => ({
        x: elevator.x + ux * lx + nx * lz,
        z: elevator.z + uz * lx + nz * lz,
      })
      const hw = elevator.width / 2
      const hd = elevator.depth / 2

      const shaftCorners = [toWorld(-hw, -hd), toWorld(hw, -hd), toWorld(hw, hd), toWorld(-hw, hd)]
      drawPolygon(shaftCorners, '#f1f5f9', '#475569', 1.5)

      const cwW = Math.min(elevator.width * 0.58, hw * 1.3)
      const cwD = Math.min(0.16, hd * 0.22)
      const cwZ = hd - cwD * 0.65
      const cwCorners = [
        toWorld(-cwW / 2, cwZ - cwD / 2),
        toWorld(cwW / 2, cwZ - cwD / 2),
        toWorld(cwW / 2, cwZ + cwD / 2),
        toWorld(-cwW / 2, cwZ + cwD / 2),
      ]
      drawPolygon(cwCorners, '#475569', '#334155', 1)

      const cabHW = Math.max(0.25, hw - 0.1)
      const cabFront = -hd + 0.08
      const cabBack = cwZ - cwD / 2 - 0.07
      const cabCorners = [
        toWorld(-cabHW, cabFront),
        toWorld(cabHW, cabFront),
        toWorld(cabHW, cabBack),
        toWorld(-cabHW, cabBack),
      ]
      drawPolygon(cabCorners, 'rgba(245, 158, 11, 0.16)', '#d97706', 1.4)
      const s0 = toScreen(cabCorners[0])
      const s1 = toScreen(cabCorners[1])
      const s2 = toScreen(cabCorners[2])
      const s3 = toScreen(cabCorners[3])
      ctx!.strokeStyle = '#d97706'
      ctx!.lineWidth = 1.35
      ctx!.beginPath()
      ctx!.moveTo(s0[0], s0[1]); ctx!.lineTo(s2[0], s2[1])
      ctx!.moveTo(s1[0], s1[1]); ctx!.lineTo(s3[0], s3[1])
      ctx!.stroke()

      const doorSpan = Math.min(elevator.width * 0.56, 1.2)
      const doorLeafW = doorSpan / 2 - 0.02
      const doorZ = -hd + 0.03
      const drawLeaf = (cx: number) => {
        const leafPts = [
          toWorld(cx - doorLeafW / 2, doorZ - 0.025),
          toWorld(cx + doorLeafW / 2, doorZ - 0.025),
          toWorld(cx + doorLeafW / 2, doorZ + 0.025),
          toWorld(cx - doorLeafW / 2, doorZ + 0.025),
        ]
        drawPolygon(leafPts, '#38bdf8', '#0284c7', 1.1)
      }
      drawLeaf(-doorSpan / 4)
      drawLeaf(doorSpan / 4)

      if (scale >= 14) {
        const [cx, cy] = toScreen({ x: elevator.x, z: elevator.z })
        const label = scale >= 22 ? '电梯 · 禁乘' : '电梯'
        ctx!.font = '600 10px system-ui, sans-serif'
        const textW = ctx!.measureText(label).width
        const padX = 5
        ctx!.fillStyle = 'rgba(255, 251, 235, 0.92)'
        ctx!.strokeStyle = '#f59e0b'
        ctx!.lineWidth = 1
        ctx!.beginPath()
        ctx!.roundRect(cx - textW / 2 - padX, cy - 8, textW + padX * 2, 16, 4)
        ctx!.fill()
        ctx!.stroke()
        ctx!.fillStyle = '#92400e'
        ctx!.fillText(label, cx - textW / 2, cy + 3.5)
      }
    })
  }

  if (props.showDoors) {
    const focusDoors = props.focusCategory === 'doors'
    currentPlan.doors.forEach((door) => {
      const isSelected = door.id === props.selectedDoorId
      const isDisabled = Boolean(door.disabled || door.status === 'disabled')
      const palette = doorPalette(door)
      const stroke = isSelected ? '#1d4ed8' : palette.stroke
      const lineW = isSelected ? 2.4 : focusDoors ? 1.6 : 1.2

      if (isSelected || focusDoors) {
        const [sx, sy] = toScreen({ x: door.x, z: door.z })
        ctx!.fillStyle = isSelected
          ? (isDisabled ? 'rgba(100, 116, 139, 0.22)' : 'rgba(37, 99, 235, 0.20)')
          : `${palette.fill}26`
        ctx!.strokeStyle = isSelected ? (isDisabled ? '#475569' : '#2563eb') : palette.stroke
        ctx!.lineWidth = isSelected ? 2 : 1.2
        ctx!.beginPath()
        ctx!.arc(sx, sy, Math.max(isSelected ? 16 : 11, (door.width * scale) * 0.62), 0, Math.PI * 2)
        ctx!.fill()
        ctx!.stroke()

        if (isSelected && door.stairId && !isDisabled) {
          const targetStair = currentPlan.stairs?.find((s) => s.id === door.stairId)
          if (targetStair) {
            const [tx, ty] = toScreen({ x: targetStair.x, z: targetStair.z })
            ctx!.save()
            ctx!.setLineDash([4, 4])
            ctx!.strokeStyle = '#059669'
            ctx!.lineWidth = 1.6
            ctx!.beginPath()
            ctx!.moveTo(sx, sy)
            ctx!.lineTo(tx, ty)
            ctx!.stroke()
            ctx!.restore()
          }
        }
      }

      if (door.doorMotion === 'sliding') {
        const offset = Math.max(0.1, 2 / scale)
        const nx = Math.sin(door.rotationY) * offset
        const nz = Math.cos(door.rotationY) * offset
        drawBox(door.x + nx, door.z + nz, door.width, 0.07, door.rotationY, palette.fill, stroke, lineW)
        drawBox(door.x - nx, door.z - nz, door.width, 0.07, door.rotationY, palette.fill, stroke, lineW)
      } else {
        drawBox(door.x, door.z, door.width, focusDoors ? 0.34 : 0.3, door.rotationY, palette.fill, stroke, lineW)
      }

      const [sx, sy] = toScreen({ x: door.x, z: door.z })
      if (isDisabled) {
        ctx!.strokeStyle = '#475569'
        ctx!.lineWidth = 1.7
        ctx!.beginPath()
        ctx!.moveTo(sx - 5, sy - 5); ctx!.lineTo(sx + 5, sy + 5)
        ctx!.moveTo(sx + 5, sy - 5); ctx!.lineTo(sx - 5, sy + 5)
        ctx!.stroke()
      } else if (door.status === 'confirmed' || door.status === 'modified') {
        ctx!.fillStyle = door.status === 'modified' ? '#2563eb' : '#059669'
        ctx!.strokeStyle = '#ffffff'
        ctx!.lineWidth = 1.5
        ctx!.beginPath()
        ctx!.arc(sx + 8, sy - 8, 4.5, 0, Math.PI * 2)
        ctx!.fill()
        ctx!.stroke()
      }

      const showImportantTag = door.doorRole === 'stair_exit' || door.doorRole === 'building_exit' || isDisabled || isSelected
      if ((focusDoors && scale >= 7) || (showImportantTag && scale >= 12) || scale >= 22) {
        const tag = showImportantTag || focusDoors ? `${door.id} ${palette.badge}` : `${door.id}`
        ctx!.font = showImportantTag || focusDoors ? '600 10px system-ui, sans-serif' : '500 10px ui-monospace, monospace'
        const textW = ctx!.measureText(tag).width
        const padX = 5
        const pillY = sy - 22
        ctx!.fillStyle = isDisabled ? '#f1f5f9' : isSelected ? '#eff6ff' : door.isExit ? '#ecfdf5' : 'rgba(255,255,255,0.94)'
        ctx!.strokeStyle = isDisabled ? '#64748b' : isSelected ? '#2563eb' : palette.stroke
        ctx!.lineWidth = 1
        ctx!.beginPath()
        ctx!.roundRect(sx - textW / 2 - padX, pillY, textW + padX * 2, 16, 4)
        ctx!.fill()
        ctx!.stroke()
        ctx!.fillStyle = isDisabled ? '#475569' : isSelected ? '#1d4ed8' : palette.stroke
        ctx!.fillText(tag, sx - textW / 2, pillY + 11.5)
      }
    })
  }

  if (props.showRooms && scale >= 12) {
    ctx.font = '11px system-ui, sans-serif'
    currentPlan.rooms.forEach((room) => {
      const centroid = room.centroid ?? room.polygon.reduce(
        (accumulator, point) => ({ x: accumulator.x + point.x / room.polygon.length, z: accumulator.z + point.z / room.polygon.length }),
        { x: 0, z: 0 },
      )
      const [x, y] = toScreen(centroid)
      const isRoomSelected = room.id !== undefined && room.id === props.selectedRoomId
      ctx!.fillStyle = isRoomSelected ? '#1d4ed8' : COLORS.roomLabel
      ctx!.font = isRoomSelected ? '600 11px system-ui, sans-serif' : '11px system-ui, sans-serif'
      const text = room.id ? `${room.label} (${room.doorIds?.length ?? 0}门)` : room.label
      ctx!.fillText(text, x - ctx!.measureText(text).width / 2, y)
    })
  }

  // User-annotated combustible / furniture boxes
  if (props.showCombustibles && currentPlan.combustibles?.length) {
    currentPlan.combustibles.forEach((zone: PlanCombustibleZone) => {
      const preset = getCombustiblePreset(zone.tag)
      const isSelected = zone.id === props.selectedZoneId
      drawBox(
        zone.x,
        zone.z,
        zone.width,
        zone.depth,
        0,
        preset.fillAlpha,
        isSelected ? '#1d4ed8' : preset.color,
        isSelected ? 2.4 : 1.4,
      )
      if (!zone.isObstacle) {
        const [zx, zy] = toScreen({ x: zone.x, z: zone.z })
        ctx!.save()
        ctx!.strokeStyle = preset.color
        ctx!.setLineDash([4, 3])
        ctx!.strokeRect(zx - (zone.width * scale) / 2 + 2, zy - (zone.depth * scale) / 2 + 2, Math.max(4, zone.width * scale - 4), Math.max(4, zone.depth * scale - 4))
        ctx!.restore()
      }
      if (scale >= 12 || isSelected) {
        const [zx, zy] = toScreen({ x: zone.x, z: zone.z })
        const label = `${zone.id} ${zone.label}`
        ctx!.font = '600 10px system-ui, sans-serif'
        const tw = ctx!.measureText(label).width
        ctx!.fillStyle = 'rgba(255, 255, 255, 0.92)'
        ctx!.strokeStyle = isSelected ? '#1d4ed8' : preset.color
        ctx!.lineWidth = 1
        ctx!.beginPath()
        ctx!.roundRect(zx - tw / 2 - 4, zy - 8, tw + 8, 15, 3)
        ctx!.fill()
        ctx!.stroke()
        ctx!.fillStyle = isSelected ? '#1d4ed8' : preset.color
        ctx!.fillText(label, zx - tw / 2, zy + 2.5)
      }
    })
  }

  // Live rubber-band box preview while dragging a combustible zone
  if (drawingBox && drawStartWorld && drawCurrentWorld && props.drawTagMode) {
    const preset = getCombustiblePreset(props.drawTagMode)
    const cx = (drawStartWorld.x + drawCurrentWorld.x) / 2
    const cz = (drawStartWorld.z + drawCurrentWorld.z) / 2
    const bw = Math.abs(drawCurrentWorld.x - drawStartWorld.x)
    const bd = Math.abs(drawCurrentWorld.z - drawStartWorld.z)
    if (bw > 0.05 && bd > 0.05) {
      ctx.save()
      ctx.setLineDash([5, 4])
      drawBox(cx, cz, bw, bd, 0, preset.fillAlpha, preset.color, 2)
      ctx.setLineDash([])
      const [sx, sy] = toScreen({ x: cx, z: cz })
      const text = `${preset.shortLabel} ${bw.toFixed(1)}×${bd.toFixed(1)}m`
      ctx.font = '600 11px system-ui, sans-serif'
      const tw = ctx.measureText(text).width
      ctx.fillStyle = 'rgba(15, 23, 42, 0.86)'
      ctx.beginPath()
      ctx.roundRect(sx - tw / 2 - 6, sy - 11, tw + 12, 20, 4)
      ctx.fill()
      ctx.fillStyle = '#ffffff'
      ctx.fillText(text, sx - tw / 2, sy + 2.5)
      ctx.restore()
    }
  }

  // Live rubber-band wall preview + CAD endpoint/edge snap marker
  if (props.wallDrawMode) {
    if (drawingWall && wallStartWorld && wallCurrentWorld) {
      const len = Math.hypot(wallCurrentWorld.x - wallStartWorld.x, wallCurrentWorld.z - wallStartWorld.z)
      if (len >= 0.05) {
        const previewPoly = buildWallPolygon(wallStartWorld, wallCurrentWorld, props.drawWallThickness || 0.2)
        drawPolygon(previewPoly, 'rgba(2, 132, 199, 0.35)', '#0284c7', 2)
        const mid = { x: (wallStartWorld.x + wallCurrentWorld.x) / 2, z: (wallStartWorld.z + wallCurrentWorld.z) / 2 }
        const [mx, my] = toScreen(mid)
        const text = `新墙 ${len.toFixed(2)} m`
        ctx.font = '600 11px system-ui, sans-serif'
        const tw = ctx.measureText(text).width
        ctx.fillStyle = 'rgba(15, 23, 42, 0.88)'
        ctx.beginPath()
        ctx.roundRect(mx - tw / 2 - 6, my - 22, tw + 12, 18, 4)
        ctx.fill()
        ctx.fillStyle = '#ffffff'
        ctx.fillText(text, mx - tw / 2, my - 9.5)
      }
    }
    if (wallSnapHint && wallSnapHint.kind !== 'none') {
      const [sx, sy] = toScreen(wallSnapHint.point)
      ctx.save()
      if (wallSnapHint.kind === 'align') {
        ctx.strokeStyle = 'rgba(14, 165, 233, 0.72)'
        ctx.lineWidth = 1.2
        ctx.setLineDash([5, 4])
        if (wallSnapHint.alignX !== undefined) {
          ctx.beginPath()
          ctx.moveTo(sx, 0)
          ctx.lineTo(sx, cssHeight)
          ctx.stroke()
        }
        if (wallSnapHint.alignZ !== undefined) {
          ctx.beginPath()
          ctx.moveTo(0, sy)
          ctx.lineTo(cssWidth, sy)
          ctx.stroke()
        }
        ctx.setLineDash([])
      }
      ctx.strokeStyle = wallSnapHint.kind === 'endpoint' ? '#059669' : '#0284c7'
      ctx.fillStyle = wallSnapHint.kind === 'endpoint' ? 'rgba(16, 185, 129, 0.25)' : 'rgba(2, 132, 199, 0.25)'
      ctx.lineWidth = 2
      if (wallSnapHint.kind === 'endpoint') {
        ctx.strokeRect(sx - 5.5, sy - 5.5, 11, 11)
        ctx.fillRect(sx - 5.5, sy - 5.5, 11, 11)
      } else {
        ctx.beginPath()
        ctx.arc(sx, sy, 5.5, 0, Math.PI * 2)
        ctx.fill()
        ctx.stroke()
      }
      ctx.restore()
    }
  }

  drawScaleBar()
}

const pointInPolygon = (pt: PlanPoint, polygon: PlanPoint[]): boolean => {
  let inside = false
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const xi = polygon[i].x; const zi = polygon[i].z
    const xj = polygon[j].x; const zj = polygon[j].z
    const intersect = ((zi > pt.z) !== (zj > pt.z)) && (pt.x < ((xj - xi) * (pt.z - zi)) / (zj - zi + 1e-12) + xi)
    if (intersect) inside = !inside
  }
  return inside
}

const hitTest = (world: PlanPoint): void => {
  const currentPlan = plan.value
  if (!currentPlan) return
  if (props.showDoors) {
    const threshold = Math.max(0.55, 16 / Math.max(scale, 1))
    let bestDoor: PlanDoorElement | null = null
    let bestDist = Infinity
    for (const door of currentPlan.doors) {
      const d = Math.hypot(door.x - world.x, door.z - world.z)
      const reach = Math.max(door.width * 0.65, threshold)
      if (d <= reach && d < bestDist) {
        bestDist = d
        bestDoor = door
      }
    }
    if (bestDoor) {
      emit('select-door', bestDoor.id)
      return
    }
  }
  if (props.showWindows) {
    const threshold = Math.max(0.55, 16 / Math.max(scale, 1))
    let bestWindow: PlanWindowElement | null = null
    let bestDist = Infinity
    for (const win of currentPlan.windows) {
      const d = Math.hypot(win.x - world.x, win.z - world.z)
      const reach = Math.max(win.width * 0.65, threshold)
      if (d <= reach && d < bestDist) {
        bestDist = d
        bestWindow = win
      }
    }
    if (bestWindow) {
      emit('select-window', bestWindow.id)
      return
    }
  }
  if (props.showCombustibles && currentPlan.combustibles?.length) {
    for (let i = currentPlan.combustibles.length - 1; i >= 0; i--) {
      const zone = currentPlan.combustibles[i]!
      if (
        Math.abs(world.x - zone.x) <= zone.width / 2 + 0.12 &&
        Math.abs(world.z - zone.z) <= zone.depth / 2 + 0.12
      ) {
        emit('select-zone', zone.id)
        return
      }
    }
  }
  if (props.showWalls && currentPlan.walls.length) {
    const reach = Math.max(0.24, 10 / Math.max(scale, 1))
    const hitWall = hitTestWall(world, currentPlan.walls, currentPlan.graph?.edges ?? [], reach)
    if (hitWall) {
      emit('select-wall', hitWall.id)
      return
    }
  }
  if (props.showRooms) {
    const hitRoom: PlanRoomElement | undefined = currentPlan.rooms.find((room) => room.polygon.length >= 3 && pointInPolygon(world, room.polygon))
    if (hitRoom && hitRoom.id !== undefined) {
      emit('select-room', hitRoom.id)
      return
    }
  }
}

let drawingBox = false
let drawStartWorld: PlanPoint | null = null
let drawCurrentWorld: PlanPoint | null = null

let drawingWall = false
let wallStartWorld: PlanPoint | null = null
let wallCurrentWorld: PlanPoint | null = null
let wallSnapHint: WallSnapResult | null = null

const resolveWallPoint = (raw: PlanPoint, forceOrtho = false, anchorStart?: PlanPoint | null): PlanPoint => {
  const currentPlan = plan.value
  if (!currentPlan) return raw
  const edges = currentPlan.graph?.edges ?? []
  const snapped = snapWallPoint(raw, currentPlan.walls, edges)
  wallSnapHint = snapped
  if (snapped.kind !== 'none') return snapped.point
  if (anchorStart) return applyWallOrthoAssist(anchorStart, raw, forceOrtho)
  return snapped.point
}

const onPointerDown = (event: PointerEvent): void => {
  if (props.wallDrawMode && event.button === 0 && canvas.value) {
    const rect = canvas.value.getBoundingClientRect()
    const raw = screenToWorld(event.clientX - rect.left, event.clientY - rect.top)
    if (raw) {
      const pt = resolveWallPoint(raw)
      drawingWall = true
      wallStartWorld = pt
      wallCurrentWorld = pt
      canvas.value.setPointerCapture(event.pointerId)
      draw()
      return
    }
  }
  if (props.drawTagMode && event.button === 0 && canvas.value) {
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
  if (event.button !== 0 && event.button !== 1 && event.button !== 2) return
  dragging = true
  dragMoved = false
  dragStart = { x: event.clientX, y: event.clientY, offsetX, offsetY }
  canvas.value?.setPointerCapture(event.pointerId)
}

const onPointerMove = (event: PointerEvent): void => {
  const element = canvas.value
  if (!element) return
  const rect = element.getBoundingClientRect()
  const world = screenToWorld(event.clientX - rect.left, event.clientY - rect.top)
  if (drawingWall && world && wallStartWorld) {
    wallCurrentWorld = resolveWallPoint(world, event.shiftKey, wallStartWorld)
    hover.value = wallCurrentWorld
    emit('hover', wallCurrentWorld)
    draw()
    return
  }
  if (props.wallDrawMode && world && !dragging) {
    const snapped = resolveWallPoint(world)
    hover.value = snapped
    emit('hover', snapped)
    draw()
    return
  }
  if (drawingBox && world) {
    drawCurrentWorld = world
    hover.value = world
    emit('hover', world)
    draw()
    return
  }
  if (dragging) {
    const dx = event.clientX - dragStart.x
    const dy = event.clientY - dragStart.y
    if (Math.hypot(dx, dy) > 4) dragMoved = true
    offsetX = dragStart.offsetX + dx
    offsetY = dragStart.offsetY + dy
    draw()
    return
  }
  hover.value = world
  emit('hover', world)
}

const onPointerUp = (event: PointerEvent): void => {
  if (drawingWall && wallStartWorld && wallCurrentWorld) {
    const startPt = wallStartWorld
    const endPt = wallCurrentWorld
    const len = Math.hypot(endPt.x - startPt.x, endPt.z - startPt.z)
    drawingWall = false
    wallStartWorld = null
    wallCurrentWorld = null
    canvas.value?.releasePointerCapture(event.pointerId)
    if (len >= 0.25) {
      emit('add-wall', { start: startPt, end: endPt })
    } else {
      hitTest(endPt)
    }
    draw()
    return
  }
  if (drawingBox && drawStartWorld && drawCurrentWorld && props.drawTagMode) {
    const bw = Math.abs(drawCurrentWorld.x - drawStartWorld.x)
    const bd = Math.abs(drawCurrentWorld.z - drawStartWorld.z)
    const cx = (drawStartWorld.x + drawCurrentWorld.x) / 2
    const cz = (drawStartWorld.z + drawCurrentWorld.z) / 2
    const tag = props.drawTagMode
    drawingBox = false
    drawStartWorld = null
    drawCurrentWorld = null
    canvas.value?.releasePointerCapture(event.pointerId)
    if (bw >= 0.35 && bd >= 0.35) {
      emit('add-zone', { x: cx, z: cz, width: bw, depth: bd, tag })
    } else if (bw < 0.2 && bd < 0.2) {
      hitTest({ x: cx, z: cz })
    }
    draw()
    return
  }
  if (dragging && !dragMoved && event.button === 0 && canvas.value) {
    const rect = canvas.value.getBoundingClientRect()
    const world = screenToWorld(event.clientX - rect.left, event.clientY - rect.top)
    if (world) hitTest(world)
  }
  dragging = false
  canvas.value?.releasePointerCapture(event.pointerId)
}

const onWheel = (event: WheelEvent): void => {
  if (!plan.value || !canvas.value) return
  event.preventDefault()
  const rect = canvas.value.getBoundingClientRect()
  const cursorX = event.clientX - rect.left
  const cursorY = event.clientY - rect.top
  const world = screenToWorld(cursorX, cursorY)
  if (!world) return
  const bounds = plan.value.bounds
  const factor = event.deltaY < 0 ? 1.12 : 1 / 1.12
  const nextScale = Math.max(fitScale * 0.25, Math.min(scale * factor, fitScale * 40))
  scale = nextScale
  offsetX = cursorX - (world.x - bounds.minX) * scale
  offsetY = cursorY - (world.z - bounds.minZ) * scale
  emitZoom()
  draw()
}

const onKeydown = (event: KeyboardEvent): void => {
  const step = 36
  if (event.key === 'ArrowLeft') { event.preventDefault(); offsetX += step; draw() }
  else if (event.key === 'ArrowRight') { event.preventDefault(); offsetX -= step; draw() }
  else if (event.key === 'ArrowUp') { event.preventDefault(); offsetY += step; draw() }
  else if (event.key === 'ArrowDown') { event.preventDefault(); offsetY -= step; draw() }
  else if (event.key === '+' || event.key === '=') { event.preventDefault(); zoomIn() }
  else if (event.key === '-' || event.key === '_') { event.preventDefault(); zoomOut() }
  else if (event.key === '0') { event.preventDefault(); fitView() }
  else if (event.key === 'Escape') {
    emit('select-door', null)
    emit('select-window', null)
    emit('select-room', null)
    emit('select-zone', null)
    emit('select-wall', null)
  }
}

const exportPng = (): void => {
  const target = canvas.value
  if (!target) return
  const link = document.createElement('a')
  link.href = target.toDataURL('image/png')
  link.download = `${props.model?.source.fileName.replace(/\.[^.]+$/, '') ?? 'firesafe'}-plan.png`
  link.click()
}

watch(plan, () => fitView())
watch(
  () => [
    props.showRaw, props.showFurnitureRef, props.showCombustibles, props.showWalls, props.showRooms,
    props.showDoors, props.showOpenings, props.showWindows, props.showElevators, props.showStairs,
    props.selectedDoorId, props.selectedWindowId, props.selectedRoomId, props.selectedZoneId,
    props.selectedWallId, props.drawTagMode, props.wallDrawMode, props.focusCategory,
    plan.value?.combustibles, plan.value?.doors, plan.value?.windows, plan.value?.walls,
  ],
  () => draw(),
  { deep: true },
)

onMounted(() => {
  resizeObserver = new ResizeObserver(() => resizeCanvas())
  if (host.value) resizeObserver.observe(host.value)
  resizeCanvas()
  fitView()
})

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
})

defineExpose({ fitView, zoomIn, zoomOut, focusPoint, exportPng })
</script>

<template>
  <div ref="host" class="plan-canvas-host">
    <canvas
      ref="canvas"
      class="plan-canvas"
      :class="{ drawing: Boolean(props.drawTagMode || props.wallDrawMode) }"
      tabindex="0"
      aria-label="二维平面图交互画布：点击门或房间核对类型，方向键平移，加减键缩放"
      @pointerdown="onPointerDown"
      @pointermove="onPointerMove"
      @pointerup="onPointerUp"
      @pointercancel="onPointerUp"
      @contextmenu.prevent
      @pointerleave="emit('hover', null)"
      @wheel="onWheel"
      @keydown="onKeydown"
      @dblclick="fitView"
    />
  </div>
</template>

<style scoped>
.plan-canvas-host { position: relative; width: 100%; height: 100%; min-height: 320px; overflow: hidden; background: #fff; }
.plan-canvas { display: block; cursor: grab; touch-action: none; }
.plan-canvas.drawing { cursor: crosshair; }
.plan-canvas.drawing:active { cursor: crosshair; }
.plan-canvas:active { cursor: grabbing; }
.plan-canvas:focus-visible { outline: 2px solid #2563eb; outline-offset: -3px; }
</style>

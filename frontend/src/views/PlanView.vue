<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  AlertTriangle,
  ArrowRight,
  Ban,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  DoorOpen,
  Download,
  FileJson,
  Flame,
  Layers,
  Lock,
  Maximize2,
  MousePointer2,
  PenLine,
  RotateCcw,
  Trash2,
  Undo2,
  ZoomIn,
  ZoomOut,
} from 'lucide-vue-next'
import SectionTitle from '../components/SectionTitle.vue'
import StepNav from '../components/StepNav.vue'
import PlanCanvas from '../components/PlanCanvas.vue'
import { saveBuildingPlan } from '../services/building-api'
import { cloudBuildingId, importedBuildingModel, importedFileName, persistImportedDrawing } from '../stores/cad-import'
import type {
  CombustibleTag,
  DoorMaterial,
  DoorRole,
  PlanCombustibleZone,
  PlanDoorElement,
  PlanPoint,
  PlanRoomElement,
  PlanWallElement,
  PlanWindowElement,
  WallMaterial,
} from '../types/building-model'
import { isSemanticModelV2 } from '../types/building-model'
import { COMBUSTIBLE_TAG_PRESETS, createCombustibleZone, getCombustiblePreset } from '../utils/combustible-tags'
import { evaluateWindowEscape } from '../utils/window-eligibility'
import {
  buildWallPolygon,
  createManualWall,
  getWallEndpoints,
  syncPlanWallsToSemanticWalls,
  WALL_MATERIAL_LABEL,
  wallLengthMeters,
  alignWallToNeighbors,
} from '../utils/wall-editor'

type SidebarTab = 'doors' | 'windows' | 'walls' | 'zones' | 'rooms' | 'layers'
type DoorFilter = 'all' | 'stair_exit' | 'room_door' | 'pending' | 'disabled'
type WallFilter = 'all' | 'outer' | 'manual' | 'disabled'

const ROLE_OPTIONS: Array<{ value: DoorRole; label: string; defaultExit: boolean }> = [
  { value: 'stair_exit', label: '楼梯出口', defaultExit: true },
  { value: 'room_door', label: '房间门', defaultExit: false },
  { value: 'building_exit', label: '安全出口', defaultExit: true },
  { value: 'elevator_door', label: '电梯门', defaultExit: false },
  { value: 'passage', label: '通道门', defaultExit: false },
]

const ROLE_LABEL: Record<DoorRole, string> = {
  stair_exit: '楼梯出口',
  room_door: '房间门',
  building_exit: '安全出口',
  elevator_door: '电梯门',
  passage: '通道门',
}

const canvasRef = ref<InstanceType<typeof PlanCanvas>>()
const hoverPoint = ref<PlanPoint | null>(null)
const zoomPercent = ref(100)
const activeTab = ref<SidebarTab>('doors')
const doorFilter = ref<DoorFilter>('all')
const wallFilter = ref<WallFilter>('all')
const selectedDoorId = ref<string | null>(null)
const selectedWindowId = ref<string | null>(null)
const selectedRoomId = ref<number | null>(null)
const selectedZoneId = ref<string | null>(null)
const selectedWallId = ref<string | null>(null)
const drawTagMode = ref<CombustibleTag | null>(null)
const wallDrawMode = ref(false)
const focusHighlight = ref(true)
const saveNotice = ref('')

const layers = ref({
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
})

const model = computed(() => importedBuildingModel.value)
const semantic = computed(() => {
  const value = model.value?.semantic
  return value && isSemanticModelV2(value) ? value : null
})
const plan = computed(() => semantic.value?.plan ?? null)
const hasPlan = computed(() => Boolean(plan.value && plan.value.walls.length))
const modelTitle = computed(() => (importedFileName.value || model.value?.source.fileName || '未命名图纸').replace(/\.[^.]+$/, ''))

const floorLevel = computed({
  get: () => plan.value?.floorLevel ?? 1,
  set: (value: number) => {
    const p = plan.value
    if (!p) return
    p.floorLevel = value
    // If switched to high-rise (>= 3), clear any previously enabled breakable windows cleanly
    if (value >= 3) {
      let cleared = 0
      p.windows.forEach((win) => {
        if (win.usableForEscape) {
          win.usableForEscape = false
          cleared += 1
        }
      })
      void commitPlanChanges(cleared ? `已切换至高层（3层+），自动锁定并取消 ${cleared} 扇破窗标记` : '已切换楼层为 3层及以上（高层禁破窗）')
      return
    }
    void commitPlanChanges(`已切换楼层为 ${value === 1 ? '首层' : '二层'}`)
  },
})

const doors = computed(() => plan.value?.doors ?? [])
const windows = computed(() => plan.value?.windows ?? [])
const walls = computed(() => plan.value?.walls ?? [])
const selectedWall = computed(() => walls.value.find((w) => w.id === selectedWallId.value) ?? null)
const isWallDisabled = (wall: PlanWallElement) => Boolean(wall.disabled || wall.status === 'disabled')
const activeWallCount = computed(() => walls.value.filter((w) => !isWallDisabled(w)).length)
const manualWallCount = computed(() => walls.value.filter((w) => w.source === 'manual' && !isWallDisabled(w)).length)
const disabledWallCount = computed(() => walls.value.filter((w) => isWallDisabled(w)).length)
const filteredWalls = computed(() => {
  if (wallFilter.value === 'outer') return walls.value.filter((w) => w.isOuter && !isWallDisabled(w))
  if (wallFilter.value === 'manual') return walls.value.filter((w) => w.source === 'manual')
  if (wallFilter.value === 'disabled') return walls.value.filter((w) => isWallDisabled(w))
  return walls.value
})
const zones = computed(() => plan.value?.combustibles ?? [])
const selectedZone = computed(() => zones.value.find((z) => z.id === selectedZoneId.value) ?? null)
const rooms = computed(() => plan.value?.rooms ?? [])
const stairs = computed(() => plan.value?.stairs ?? [])
const elevators = computed(() => plan.value?.elevators ?? [])
const windowCount = computed(() => windows.value.length)
const escapableWindowCount = computed(() => windows.value.filter((win) => win.usableForEscape && evaluateWindowEscape(win, plan.value, floorLevel.value).eligible).length)
const planWarnings = computed(() => plan.value?.warnings ?? [])

const roleOf = (door: PlanDoorElement): DoorRole => door.doorRole ?? (door.isExit ? 'building_exit' : 'room_door')
const isDoorDisabled = (door: PlanDoorElement) => Boolean(door.disabled || door.status === 'disabled')

const roleStats = computed(() => {
  const stats = {
    stair_exit: 0,
    room_door: 0,
    building_exit: 0,
    elevator_door: 0,
    passage: 0,
    disabled: 0,
    reviewed: 0,
    total: doors.value.length,
  }
  doors.value.forEach((door) => {
    if (isDoorDisabled(door)) {
      stats.disabled += 1
      stats.reviewed += 1
      return
    }
    stats[roleOf(door)] += 1
    if (door.status !== 'auto') stats.reviewed += 1
  })
  return stats
})

const reviewProgress = computed(() => (
  roleStats.value.total ? Math.round((roleStats.value.reviewed / roleStats.value.total) * 100) : 100
))

const filteredDoors = computed(() => {
  if (doorFilter.value === 'all') return doors.value
  if (doorFilter.value === 'pending') return doors.value.filter((door) => door.status === 'auto' && !door.disabled)
  if (doorFilter.value === 'disabled') return doors.value.filter((door) => isDoorDisabled(door))
  if (doorFilter.value === 'stair_exit') {
    return doors.value.filter((door) => !isDoorDisabled(door) && (roleOf(door) === 'stair_exit' || roleOf(door) === 'building_exit'))
  }
  return doors.value.filter((door) => !isDoorDisabled(door) && roleOf(door) === doorFilter.value)
})

const selectedDoor = computed(() => doors.value.find((door) => door.id === selectedDoorId.value) ?? null)
const selectedWindow = computed(() => windows.value.find((win) => win.id === selectedWindowId.value) ?? null)
const selectedWindowMeta = computed(() => (
  selectedWindow.value ? evaluateWindowEscape(selectedWindow.value, plan.value, floorLevel.value) : null
))
const selectedRoom = computed(() => rooms.value.find((room) => room.id === selectedRoomId.value) ?? null)

const windowEligibilityMap = computed(() => {
  const map = new Map<string, { eligible: boolean; reason: string | null }>()
  windows.value.forEach((win) => {
    map.set(win.id, evaluateWindowEscape(win, plan.value, floorLevel.value))
  })
  return map
})

watch(
  doors,
  (list) => {
    if (!list.length) {
      selectedDoorId.value = null
      return
    }
    if (!selectedDoorId.value && !selectedWindowId.value && selectedRoomId.value === null) {
      const priority = list.find((door) => roleOf(door) === 'stair_exit') ?? list[0]
      selectedDoorId.value = priority.id
    } else if (selectedDoorId.value && !list.some((door) => door.id === selectedDoorId.value)) {
      selectedDoorId.value = list[0].id
    }
  },
  { immediate: true },
)

const roomNameById = (roomId: number) => {
  const room = rooms.value.find((item) => item.id === roomId)
  return room ? `${room.label} #${room.id}` : `房间 #${roomId}`
}

const doorContextText = (door: PlanDoorElement) => {
  if (isDoorDisabled(door)) return '已停用：不作为疏散通道或出口，模拟中视为封闭墙体'
  const parts: string[] = []
  if (door.connectedRoomIds?.length) {
    parts.push(`连接 ${door.connectedRoomIds.map(roomNameById).join(' ↔ ')}`)
  }
  if (door.stairId) parts.push(`关联楼梯 ${door.stairId}`)
  if (door.elevatorId) parts.push(`关联电梯 ${door.elevatorId}`)
  return parts.length ? parts.join(' · ') : '未自动匹配封闭房间（可手动归类）'
}

const motionLabel = (motion?: string) => (
  motion === 'sliding' ? '推拉门' : motion === 'swing' ? '平开门' : '常规门'
)

const statusBadgeLabel = (status: PlanDoorElement['status']) => (
  status === 'disabled' ? '已停用' : status === 'confirmed' ? '已确认' : status === 'modified' ? '已修改' : '待审核'
)

let noticeTimer = 0
const notifySaved = (text: string) => {
  saveNotice.value = text
  window.clearTimeout(noticeTimer)
  noticeTimer = window.setTimeout(() => { saveNotice.value = '' }, 2600)
}

async function commitPlanChanges(notice = '审核记录已保存到本地模型') {
  const current = model.value
  const sem = semantic.value
  const currentPlan = plan.value
  if (!current || !sem || !currentPlan) return

  currentPlan.graph.stats = {
    ...currentPlan.graph.stats,
    wallCount: activeWallCount.value,
    stairExitCount: roleStats.value.stair_exit,
    roomDoorCount: roleStats.value.room_door,
    buildingExitCount: roleStats.value.building_exit,
    elevatorDoorCount: roleStats.value.elevator_door,
    passageDoorCount: roleStats.value.passage,
    reviewedDoorCount: roleStats.value.reviewed,
    reviewedWallCount: walls.value.filter((w) => (w.status && w.status !== 'auto') || w.source === 'manual').length,
    escapableWindowCount: escapableWindowCount.value,
    combustibleCount: zones.value.length,
  }

  currentPlan.doors.forEach((door, index) => {
    const target = sem.doors[index]
    if (target) {
      target.isExit = isDoorDisabled(door) ? false : door.isExit
      target.doorRole = roleOf(door)
    }
  })
  currentPlan.rooms.forEach((room, index) => {
    const target = sem.rooms[index]
    if (target) target.label = room.label
  })
  sem.walls = syncPlanWallsToSemanticWalls(currentPlan, sem.walls)

  const updated = { ...current, semantic: { ...sem, plan: { ...currentPlan } } }
  await persistImportedDrawing(updated)
  if (cloudBuildingId.value) {
    try {
      const floorIdx = currentPlan.floorLevel ?? 1
      const floorName = floorIdx === 1 ? '首层' : floorIdx === 2 ? '二层' : '三层及以上'
      await saveBuildingPlan(cloudBuildingId.value, updated.semantic.plan, sem.source.scaleToMeters, floorIdx, floorName)
      notifySaved(`${notice}（已同步数据库）`)
      return
    } catch {
      notifySaved(`${notice}（本地已保存，云端暂未连接）`)
      return
    }
  }
  notifySaved(notice)
}

function selectDoor(doorId: string | null, centerOnCanvas = false) {
  selectedDoorId.value = doorId
  if (doorId) {
    selectedWindowId.value = null
    selectedRoomId.value = null
    selectedZoneId.value = null
    selectedWallId.value = null
    activeTab.value = 'doors'
    if (centerOnCanvas) {
      const target = doors.value.find((door) => door.id === doorId)
      if (target) canvasRef.value?.focusPoint(target.x, target.z)
    }
  }
}

function selectWindow(windowId: string | null, centerOnCanvas = false) {
  selectedWindowId.value = windowId
  if (windowId) {
    selectedDoorId.value = null
    selectedRoomId.value = null
    selectedZoneId.value = null
    selectedWallId.value = null
    activeTab.value = 'windows'
    if (centerOnCanvas) {
      const target = windows.value.find((win) => win.id === windowId)
      if (target) canvasRef.value?.focusPoint(target.x, target.z)
    }
  }
}

function selectRoom(roomId: number | null, centerOnCanvas = false) {
  selectedRoomId.value = roomId
  if (roomId !== null) {
    selectedDoorId.value = null
    selectedWindowId.value = null
    selectedZoneId.value = null
    selectedWallId.value = null
    activeTab.value = 'rooms'
    if (centerOnCanvas) {
      const target = rooms.value.find((room) => room.id === roomId)
      if (target?.centroid) canvasRef.value?.focusPoint(target.centroid.x, target.centroid.z)
    }
  }
}

function selectZone(zoneId: string | null, centerOnCanvas = false) {
  selectedZoneId.value = zoneId
  if (zoneId) {
    selectedDoorId.value = null
    selectedWindowId.value = null
    selectedRoomId.value = null
    selectedWallId.value = null
    activeTab.value = 'zones'
    if (centerOnCanvas) {
      const target = zones.value.find((z) => z.id === zoneId)
      if (target) canvasRef.value?.focusPoint(target.x, target.z)
    }
  }
}

function selectWall(wallId: string | null, centerOnCanvas = false) {
  selectedWallId.value = wallId
  if (wallId) {
    selectedDoorId.value = null
    selectedWindowId.value = null
    selectedRoomId.value = null
    selectedZoneId.value = null
    activeTab.value = 'walls'
    if (centerOnCanvas) {
      const target = walls.value.find((w) => w.id === wallId)
      if (target) {
        const { start, end } = getWallEndpoints(target, plan.value?.graph?.edges ?? [])
        canvasRef.value?.focusPoint((start.x + end.x) / 2, (start.z + end.z) / 2)
      }
    }
  }
}

function enterBrowseMode() {
  drawTagMode.value = null
  wallDrawMode.value = false
}

function toggleWallDrawMode() {
  wallDrawMode.value = !wallDrawMode.value
  if (wallDrawMode.value) drawTagMode.value = null
}

function toggleDrawTag(tag: CombustibleTag | null) {
  wallDrawMode.value = false
  drawTagMode.value = drawTagMode.value === tag ? null : tag
}

function addWallFromCanvas(payload: { start: PlanPoint; end: PlanPoint }) {
  const currentPlan = plan.value
  if (!currentPlan) return
  const defaultThickness = semantic.value?.metadata?.wallThickness ?? 0.2
  const defaultHeight = semantic.value?.metadata?.wallHeight ?? 3.0
  const created = createManualWall(payload.start, payload.end, currentPlan.walls, defaultThickness, defaultHeight)
  currentPlan.walls = [...currentPlan.walls, created]
  selectWall(created.id, false)
  void commitPlanChanges(`已人工补画墙体 ${created.id}（并同步至 3D 模型）`)
}

function toggleWallOuter(wall: PlanWallElement) {
  wall.isOuter = !wall.isOuter
  wall.status = 'modified'
  void commitPlanChanges(`${wall.id} 已标记为「${wall.isOuter ? '外墙' : '内墙'}」`)
}

function setWallMaterial(wall: PlanWallElement, material: WallMaterial) {
  wall.wallMaterial = material
  wall.status = 'modified'
  void commitPlanChanges(`${wall.id} 材质已设为「${WALL_MATERIAL_LABEL[material]}」`)
}

function updateWallDimensions(wall: PlanWallElement, thickness: number, height: number) {
  const edges = plan.value?.graph?.edges ?? []
  const { start, end } = getWallEndpoints(wall, edges)
  const cleanT = Math.max(0.06, Math.min(0.8, Number(thickness) || 0.2))
  const cleanH = Math.max(1.5, Math.min(8.0, Number(height) || 3.0))
  wall.thickness = Number(cleanT.toFixed(2))
  wall.height = Number(cleanH.toFixed(2))
  wall.start = start
  wall.end = end
  wall.polygon = buildWallPolygon(start, end, wall.thickness)
  wall.status = 'modified'
  void commitPlanChanges(`已调整 ${wall.id} 尺寸（厚 ${wall.thickness}m · 高 ${wall.height}m）`)
}

function toggleWallDisabled(wall: PlanWallElement) {
  const nextDisabled = !isWallDisabled(wall)
  wall.disabled = nextDisabled
  wall.status = nextDisabled ? 'disabled' : 'modified'
  void commitPlanChanges(
    nextDisabled
      ? `已停用误识别墙 ${wall.id}（不再阻火，并同步 3D 剔除）`
      : `已恢复墙体 ${wall.id}`,
  )
}

function deleteManualWall(wallId: string) {
  const currentPlan = plan.value
  if (!currentPlan) return
  currentPlan.walls = currentPlan.walls.filter((w) => w.id !== wallId)
  if (selectedWallId.value === wallId) selectedWallId.value = null
  void commitPlanChanges(`已删除人工补画墙 ${wallId}`)
}

function alignSelectedWall(wall: PlanWallElement) {
  const currentPlan = plan.value
  if (!currentPlan) return
  const edges = currentPlan.graph?.edges ?? []
  const aligned = alignWallToNeighbors(wall, currentPlan.walls, edges)
  wall.start = aligned.start
  wall.end = aligned.end
  wall.polygon = aligned.polygon
  wall.status = 'modified'
  void commitPlanChanges(`${wall.id} 已吸附对齐至邻近墙端点并正交规整`)
}

function addZoneFromCanvas(payload: { x: number; z: number; width: number; depth: number; tag: CombustibleTag }) {
  const currentPlan = plan.value
  if (!currentPlan) return
  if (!currentPlan.combustibles) currentPlan.combustibles = []
  const newZone = createCombustibleZone(payload.tag, payload.x, payload.z, payload.width, payload.depth, currentPlan.combustibles)
  currentPlan.combustibles = [...currentPlan.combustibles, newZone]
  selectZone(newZone.id, false)
  void commitPlanChanges(`已添加可燃区 ${newZone.id}（${newZone.label}）`)
}

function setZoneTag(zone: PlanCombustibleZone, tag: CombustibleTag) {
  const preset = getCombustiblePreset(tag)
  zone.tag = preset.tag
  zone.label = preset.shortLabel
  zone.fireBoost = preset.fireBoost
  zone.smokeBoost = preset.smokeBoost
  zone.isObstacle = preset.isObstacle
  void commitPlanChanges(`已更新 ${zone.id} 为「${preset.shortLabel}」`)
}

function toggleZoneObstacle(zone: PlanCombustibleZone) {
  zone.isObstacle = !zone.isObstacle
  void commitPlanChanges(`${zone.id} 已设为${zone.isObstacle ? '行人障碍物' : '可行走区'}`)
}

function deleteZone(zoneId: string) {
  const currentPlan = plan.value
  if (!currentPlan?.combustibles) return
  currentPlan.combustibles = currentPlan.combustibles.filter((item) => item.id !== zoneId)
  if (selectedZoneId.value === zoneId) selectedZoneId.value = null
  void commitPlanChanges(`已删除标注区域 ${zoneId}`)
}

function clearAllZones() {
  const currentPlan = plan.value
  if (!currentPlan?.combustibles?.length) return
  currentPlan.combustibles = []
  selectedZoneId.value = null
  void commitPlanChanges('已清空全部家具/可燃区标注')
}

function stepDoor(direction: -1 | 1, pendingOnly = false) {
  const list = doors.value
  if (!list.length) return
  if (pendingOnly) {
    const nextPending = list.find((d) => d.id !== selectedDoorId.value && d.status === 'auto' && !d.disabled)
    if (nextPending) {
      selectDoor(nextPending.id, true)
      return
    }
  }
  const idx = list.findIndex((d) => d.id === selectedDoorId.value)
  const nextIdx = idx < 0 ? 0 : (idx + direction + list.length) % list.length
  selectDoor(list[nextIdx].id, true)
}

function setDoorRole(door: PlanDoorElement, role: DoorRole) {
  const option = ROLE_OPTIONS.find((item) => item.value === role)
  door.disabled = false
  door.doorRole = role
  door.isExit = role === 'elevator_door' ? false : (option ? option.defaultExit : door.isExit)
  if (!door.doorMaterial) {
    door.doorMaterial = role === 'stair_exit' || role === 'building_exit' ? 'fire_door' : 'wood'
    door.fireRatingSeconds = door.doorMaterial === 'fire_door' ? 50 : 14
  }
  door.status = 'modified'
  void commitPlanChanges(`已将 ${door.id} 归类为「${ROLE_LABEL[role]}」`)
}

function doorMaterialOf(door: PlanDoorElement): DoorMaterial {
  if (door.doorMaterial === 'fire_door' || door.doorMaterial === 'wood') return door.doorMaterial
  const r = roleOf(door)
  return r === 'stair_exit' || r === 'building_exit' ? 'fire_door' : 'wood'
}

function setDoorMaterial(door: PlanDoorElement, material: DoorMaterial) {
  door.doorMaterial = material
  door.fireRatingSeconds = material === 'fire_door' ? 50 : 14
  if (door.status === 'auto') door.status = 'modified'
  void commitPlanChanges(`${door.id} 门体材质已设为「${material === 'fire_door' ? '防火门 (50s)' : '普通木门 (14s)'}」`)
}

function toggleDoorExit(door: PlanDoorElement) {
  if (isDoorDisabled(door) || roleOf(door) === 'elevator_door') return
  door.isExit = !door.isExit
  door.status = 'modified'
  void commitPlanChanges(`${door.id} 已${door.isExit ? '设为逃生出口' : '取消出口标记'}`)
}

function toggleDoorDisabled(door: PlanDoorElement) {
  const nextDisabled = !isDoorDisabled(door)
  door.disabled = nextDisabled
  if (nextDisabled) {
    door.isExit = false
    door.status = 'disabled'
    void commitPlanChanges(`已停用 ${door.id}（不参与逃生通行与出口统计）`)
  } else {
    const role = roleOf(door)
    const option = ROLE_OPTIONS.find((item) => item.value === role)
    door.isExit = role === 'elevator_door' ? false : (option ? option.defaultExit : false)
    door.status = role !== (door.autoRole ?? 'room_door') ? 'modified' : 'auto'
    void commitPlanChanges(`已恢复启用 ${door.id}`)
  }
}

function confirmDoorAndAdvance(door: PlanDoorElement) {
  if (door.status === 'auto') door.status = 'confirmed'
  void commitPlanChanges(`已确认 ${door.id}`)
  stepDoor(1, true)
}

function revokeDoorConfirmation(door: PlanDoorElement) {
  door.status = 'auto'
  void commitPlanChanges(`已取消 ${door.id} 的确认状态，退回待审核`)
}

function resetDoor(door: PlanDoorElement) {
  const autoRole = door.autoRole ?? 'room_door'
  const option = ROLE_OPTIONS.find((item) => item.value === autoRole)
  door.disabled = false
  door.doorRole = autoRole
  door.isExit = autoRole === 'elevator_door' ? false : (option ? option.defaultExit : false)
  door.reviewNote = ''
  door.status = 'auto'
  void commitPlanChanges(`已还原 ${door.id} 自动识别结果`)
}

function updateDoorNote(door: PlanDoorElement, note: string) {
  door.reviewNote = note
  if (door.status === 'auto' && note.trim()) door.status = 'modified'
  void commitPlanChanges('已保存审核备注')
}

function toggleWindowEscape(win: PlanWindowElement) {
  const check = evaluateWindowEscape(win, plan.value, floorLevel.value)
  if (!check.eligible) {
    notifySaved(`无法开启破窗：${check.reason}`)
    return
  }
  win.usableForEscape = !win.usableForEscape
  win.status = win.usableForEscape ? 'modified' : 'confirmed'
  void commitPlanChanges(`${win.id} 已${win.usableForEscape ? '设为允许破窗逃生' : '取消破窗逃生'}`)
}

function updateRoomLabel(room: PlanRoomElement, label: string) {
  room.label = label.trim() || '房间'
  void commitPlanChanges(`已更新房间名称：${room.label}`)
}

function confirmAllAuto() {
  doors.value.forEach((door) => {
    if (door.status === 'auto' && !door.disabled) door.status = 'confirmed'
  })
  void commitPlanChanges('已批量确认全部待审门节点')
}

function exportAuditJson() {
  if (!plan.value || !model.value) return
  const payload = {
    schema: 'firesafe-plan-audit@1',
    exportedAt: new Date().toISOString(),
    sourceFile: model.value.source.fileName,
    floorLevel: floorLevel.value,
    scaleToMeters: semantic.value?.source.scaleToMeters ?? 1,
    summary: {
      wallCount: plan.value.graph.stats.wallCount,
      roomCount: rooms.value.length,
      stairCount: stairs.value.length,
      elevatorCount: elevators.value.length,
      doorCount: doors.value.length,
      stairExitCount: roleStats.value.stair_exit,
      roomDoorCount: roleStats.value.room_door,
      buildingExitCount: roleStats.value.building_exit,
      elevatorDoorCount: roleStats.value.elevator_door,
      disabledDoorCount: roleStats.value.disabled,
      escapableWindowCount: escapableWindowCount.value,
      reviewedDoorCount: roleStats.value.reviewed,
    },
    stairs: stairs.value,
    elevators: elevators.value,
    windows: windows.value.map((w) => ({
      id: w.id,
      width: w.width,
      sillHeight: w.sillHeight ?? 0.9,
      usableForEscape: Boolean(w.usableForEscape),
      ...evaluateWindowEscape(w, plan.value, floorLevel.value),
    })),
    rooms: rooms.value.map((room) => ({
      id: room.id,
      label: room.label,
      area: room.area,
      centroid: room.centroid,
      doorIds: room.doorIds ?? [],
    })),
    doors: doors.value.map((door) => ({
      id: door.id,
      doorRole: roleOf(door),
      autoRole: door.autoRole ?? roleOf(door),
      isExit: door.isExit,
      disabled: isDoorDisabled(door),
      status: door.status,
      width: door.width,
      doorMotion: door.doorMotion,
      x: door.x,
      z: door.z,
      connectedRoomIds: door.connectedRoomIds ?? [],
      stairId: door.stairId ?? null,
      elevatorId: door.elevatorId ?? null,
      doorMaterial: doorMaterialOf(door),
      fireRatingSeconds: door.fireRatingSeconds ?? (doorMaterialOf(door) === 'fire_door' ? 50 : 14),
      reviewNote: door.reviewNote ?? '',
    })),
    combustibles: zones.value,
  }
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `${modelTitle.value}-plan-audit.json`
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 500)
  notifySaved('已导出人工核对记录 (.json)')
}

const fitView = () => canvasRef.value?.fitView()
const zoomIn = () => canvasRef.value?.zoomIn()
const zoomOut = () => canvasRef.value?.zoomOut()
const exportPng = () => canvasRef.value?.exportPng()
const hoverText = computed(() => {
  if (wallDrawMode.value) {
    return hoverPoint.value
      ? `左键拖拽两点补画墙体（自动端点吸附 · 按住 Shift 正交）· (${hoverPoint.value.x.toFixed(2)}, ${hoverPoint.value.z.toFixed(2)}m)`
      : '补画墙体模式：左键拖拽两点拉出新墙段，绿框代表已吸附现有墙端点'
  }
  if (drawTagMode.value) {
    const preset = getCombustiblePreset(drawTagMode.value)
    return hoverPoint.value
      ? `左键拖拽框选「${preset.shortLabel}」· 右键拖拽平移 · (${hoverPoint.value.x.toFixed(1)}, ${hoverPoint.value.z.toFixed(1)}m)`
      : `框选标注模式：左键在图中拖出「${preset.shortLabel}」范围`
  }
  if (!hoverPoint.value) return '点击图上门、窗、墙、家具或房间审核 · 右侧列表滚轮浏览'
  return `X ${hoverPoint.value.x.toFixed(2)} m · Z ${hoverPoint.value.z.toFixed(2)} m`
})
</script>

<template>
  <div class="page-content plan-view">
    <div class="page-heading">
      <div>
        <StepNav />
        <h2>二维平面图与人工审核</h2>
        <p>自动识别楼梯出口、房间门、电梯禁区与可破窗外窗；支持单门停用/撤销确认、合标外窗破窗设置并同步至数据库。</p>
      </div>
    </div>

    <section v-if="!hasPlan" class="panel plan-empty">
      <DoorOpen :size="36" />
      <b>还没有可用的平面数据</b>
      <p>请先在「AI 图纸解析」页上传 DXF 并完成识别，系统会自动识别楼梯出口与房间门并生成可审核平面图。</p>
      <RouterLink to="/blueprint" class="primary-button">去上传图纸 <ArrowRight :size="16" /></RouterLink>
    </section>

    <div v-else class="plan-workbench-layout">
      <section class="panel model-panel">
        <SectionTitle :title="modelTitle" subtitle="点击图上门、窗或房间核对 · 滚轮/按钮缩放" tag="2D REVIEW">
          <div class="viewer-tools">
            <button type="button" aria-label="缩小视图" title="缩小视图 (-)" @click="zoomOut"><ZoomOut :size="16" /></button>
            <button type="button" aria-label="放大视图" title="放大视图 (+)" @click="zoomIn"><ZoomIn :size="16" /></button>
            <button type="button" aria-label="适配视图" title="适配视图 (0)" @click="fitView"><Maximize2 :size="16" /></button>
            <button type="button" aria-label="导出平面图 PNG" title="导出 PNG" @click="exportPng"><Download :size="16" /></button>
            <button type="button" class="audit-export-btn" aria-label="导出核对数据 JSON" @click="exportAuditJson">
              <FileJson :size="15" /><span>导出记录</span>
            </button>
          </div>
        </SectionTitle>
        <div class="combustible-toolbar" role="toolbar" aria-label="墙体补画与家具可燃物标注">
          <button
            type="button"
            class="tag-mode-btn"
            :class="{ active: drawTagMode === null && !wallDrawMode }"
            @click="enterBrowseMode"
          >
            <MousePointer2 :size="12" />浏览选择
          </button>
          <button
            type="button"
            class="tag-mode-btn wall-tool-btn"
            :class="{ active: wallDrawMode }"
            title="拖拽两点补画墙段，自动吸附墙端点并同步至 3D 模型"
            @click="toggleWallDrawMode"
          >
            <PenLine :size="12" />补画墙体
          </button>
          <span class="toolbar-divider" />
          <span class="toolbar-hint"><Flame :size="12" />框选可燃物：</span>
          <button
            v-for="preset in COMBUSTIBLE_TAG_PRESETS"
            :key="preset.tag"
            type="button"
            class="tag-mode-btn"
            :class="{ active: drawTagMode === preset.tag }"
            :title="preset.description"
            @click="toggleDrawTag(preset.tag)"
          >
            <i :style="{ background: preset.color }" />{{ preset.shortLabel }}
          </button>
          <button
            type="button"
            class="tag-mode-btn focus-toggle-btn"
            :class="{ active: focusHighlight }"
            title="切换右侧所选分类（门/窗/墙）在图上的全显分色高亮"
            @click="focusHighlight = !focusHighlight"
          >
            {{ focusHighlight ? '同色全显: 开' : '同色全显: 关' }}
          </button>
        </div>
        <div class="plan-stage">
          <PlanCanvas
            ref="canvasRef"
            :model="model"
            v-bind="layers"
            :selected-door-id="selectedDoorId"
            :selected-window-id="selectedWindowId"
            :selected-room-id="selectedRoomId"
            :selected-zone-id="selectedZoneId"
            :selected-wall-id="selectedWallId"
            :draw-tag-mode="drawTagMode"
            :wall-draw-mode="wallDrawMode"
            :draw-wall-thickness="semantic?.metadata?.wallThickness ?? 0.2"
            :focus-category="focusHighlight ? activeTab : 'all'"
            @hover="hoverPoint = $event"
            @zoom-change="zoomPercent = $event"
            @select-door="selectDoor($event, false)"
            @select-window="selectWindow($event, false)"
            @select-room="selectRoom($event, false)"
            @select-zone="selectZone($event, false)"
            @select-wall="selectWall($event, false)"
            @add-zone="addZoneFromCanvas"
            @add-wall="addWallFromCanvas"
          />
          <div v-if="focusHighlight && (activeTab === 'doors' || activeTab === 'windows' || activeTab === 'walls')" class="focus-legend-pill">
            <template v-if="activeTab === 'doors'">
              <b>全部门色标</b>
              <span><i style="background:#10b981" />楼梯/安全出口</span>
              <span><i style="background:#f59e0b" />房间门</span>
              <span><i style="background:#fbbf24;border:1px solid #92400e" />电梯门</span>
              <span><i style="background:#94a3b8" />通道/停用</span>
            </template>
            <template v-else-if="activeTab === 'windows'">
              <b>全部窗色标</b>
              <span><i style="background:#f97316" />已设破窗</span>
              <span><i style="background:#38bdf8" />合标可选</span>
              <span><i style="background:#94a3b8" />不合标(不可破)</span>
            </template>
            <template v-else-if="activeTab === 'walls'">
              <b>全部墙色标</b>
              <span><i style="background:#1d4ed8" />外墙</span>
              <span><i style="background:#64748b" />内墙</span>
              <span><i style="background:#dc2626" />防火隔墙</span>
              <span><i style="background:#0891b2" />人工补画</span>
            </template>
          </div>
        </div>
        <div class="plan-statusbar">
          <span><MousePointer2 :size="14" />{{ hoverText }}</span>
          <span class="statusbar-metrics">
            <span>缩放 {{ zoomPercent }}%</span>
            <span>有效墙 {{ activeWallCount }}</span>
            <span>出口 {{ roleStats.stair_exit + roleStats.building_exit }}</span>
            <span>破窗 {{ escapableWindowCount }}</span>
            <span>家具 {{ zones.length }}</span>
          </span>
        </div>
      </section>

      <aside class="plan-sidebar">
        <!-- 紧凑审核进度与楼层设置 -->
        <section class="panel audit-summary">
          <div class="audit-head">
            <div>
              <ClipboardCheck :size="15" />
              <b>审核 {{ roleStats.reviewed }}/{{ roleStats.total }}</b>
              <span class="audit-pct">{{ reviewProgress }}%</span>
            </div>
            <label class="floor-select">
              <span>楼层</span>
              <select v-model.number="floorLevel" aria-label="当前建筑楼层">
                <option :value="1">首层(1F)</option>
                <option :value="2">二层(2F)</option>
                <option :value="3">3层及以上(禁破窗)</option>
              </select>
            </label>
          </div>
          <div class="audit-progress-track" role="progressbar" :aria-valuenow="reviewProgress" aria-valuemin="0" aria-valuemax="100">
            <i :style="{ width: `${reviewProgress}%` }"></i>
          </div>
          <div class="audit-pills-line">
            <span class="pill-stair">楼梯口 <b>{{ roleStats.stair_exit }}</b></span>
            <span class="pill-exit">安全口 <b>{{ roleStats.building_exit }}</b></span>
            <span class="pill-room">房门 <b>{{ roleStats.room_door }}</b></span>
            <span class="pill-elev">破窗 <b>{{ escapableWindowCount }}</b></span>
          </div>
        </section>

        <!-- 选中项人工核对器 -->
        <section class="panel review-inspector">
          <template v-if="selectedDoor">
            <div class="inspector-head">
              <div>
                <span class="inspector-id" :class="{ disabled: isDoorDisabled(selectedDoor) }">{{ selectedDoor.id }}</span>
                <b>{{ selectedDoor.width.toFixed(2) }}m · {{ motionLabel(selectedDoor.doorMotion) }}</b>
              </div>
              <div class="head-right">
                <span class="status-pill" :class="selectedDoor.status">{{ statusBadgeLabel(selectedDoor.status) }}</span>
                <div class="step-arrows">
                  <button type="button" title="上一扇门" aria-label="上一扇门" @click="stepDoor(-1)"><ChevronLeft :size="14" /></button>
                  <button type="button" title="下一扇门" aria-label="下一扇门" @click="stepDoor(1)"><ChevronRight :size="14" /></button>
                </div>
              </div>
            </div>
            <p class="inspector-context">{{ doorContextText(selectedDoor) }}</p>

            <div class="role-grid" role="group" aria-label="门角色选择">
              <button
                v-for="opt in ROLE_OPTIONS"
                :key="opt.value"
                type="button"
                class="role-btn"
                :class="{ active: !isDoorDisabled(selectedDoor) && roleOf(selectedDoor) === opt.value }"
                @click="setDoorRole(selectedDoor, opt.value)"
              >
                {{ opt.label }}
              </button>
            </div>

            <label class="exit-switch" :class="{ locked: isDoorDisabled(selectedDoor) || roleOf(selectedDoor) === 'elevator_door' }">
              <span>
                {{ roleOf(selectedDoor) === 'elevator_door' ? '电梯门不可设为逃生出口' : isDoorDisabled(selectedDoor) ? '门已停用（取消出口）' : '作为火场疏散有效出口（isExit）' }}
              </span>
              <input
                type="checkbox"
                :checked="selectedDoor.isExit"
                :disabled="isDoorDisabled(selectedDoor) || roleOf(selectedDoor) === 'elevator_door'"
                @change="toggleDoorExit(selectedDoor)"
              />
              <i></i>
            </label>

            <div v-if="!isDoorDisabled(selectedDoor) && roleOf(selectedDoor) !== 'elevator_door'" class="door-material-row">
              <span>门体材质耐火</span>
              <div class="material-pills">
                <button
                  type="button"
                  :class="{ active: doorMaterialOf(selectedDoor) === 'wood' }"
                  @click="setDoorMaterial(selectedDoor, 'wood')"
                >普通木门 (14s)</button>
                <button
                  type="button"
                  :class="{ active: doorMaterialOf(selectedDoor) === 'fire_door' }"
                  @click="setDoorMaterial(selectedDoor, 'fire_door')"
                >防火门 (50s)</button>
              </div>
            </div>

            <input
              class="note-input"
              type="text"
              :value="selectedDoor.reviewNote ?? ''"
              placeholder="审核备注（如：北侧防火门 / CAD 误识别已停用）"
              @change="updateDoorNote(selectedDoor, ($event.target as HTMLInputElement).value)"
            />

            <div class="inspector-actions">
              <button
                v-if="selectedDoor.status === 'confirmed'"
                type="button"
                class="revoke-btn"
                @click="revokeDoorConfirmation(selectedDoor)"
              >
                <Undo2 :size="14" />撤销确认
              </button>
              <button
                v-else-if="!isDoorDisabled(selectedDoor)"
                type="button"
                class="primary-button confirm-btn"
                @click="confirmDoorAndAdvance(selectedDoor)"
              >
                <Check :size="14" />确认并下一处
              </button>
              <button
                type="button"
                class="disable-btn"
                :class="{ active: isDoorDisabled(selectedDoor) }"
                :title="isDoorDisabled(selectedDoor) ? '恢复启用此门' : '停用/取消此门设置（误识别或封死）'"
                @click="toggleDoorDisabled(selectedDoor)"
              >
                <Ban :size="13" />{{ isDoorDisabled(selectedDoor) ? '恢复' : '停用' }}
              </button>
              <button type="button" class="ghost-btn" title="恢复自动识别" @click="resetDoor(selectedDoor)">
                <RotateCcw :size="13" />还原
              </button>
            </div>
          </template>

          <template v-else-if="selectedWindow">
            <div class="inspector-head">
              <div>
                <span class="inspector-id window-id">{{ selectedWindow.id }}</span>
                <b>宽 {{ selectedWindow.width.toFixed(2) }}m · 窗台 {{ (selectedWindow.sillHeight ?? 0.9).toFixed(2) }}m</b>
              </div>
              <span class="status-pill" :class="!selectedWindowMeta?.eligible ? 'disabled' : selectedWindow.usableForEscape ? 'modified' : 'auto'">
                {{ !selectedWindowMeta?.eligible ? '不可破窗' : selectedWindow.usableForEscape ? '已设破窗' : '可配置' }}
              </span>
            </div>
            <p class="inspector-context">
              <template v-if="selectedWindowMeta?.eligible">
                符合低层外墙破窗逃生尺寸规范：当所属房间门被烟火封堵时，人员可由此破窗应急撤离。
              </template>
              <template v-else>
                <Lock :size="12" style="display:inline;vertical-align:-2px;margin-right:3px;" />
                当前不可设破窗：{{ selectedWindowMeta?.reason }}
              </template>
            </p>
            <label class="exit-switch" :class="{ locked: !selectedWindowMeta?.eligible }">
              <span>允许破窗逃生（应急出口）</span>
              <input
                type="checkbox"
                :checked="Boolean(selectedWindow.usableForEscape && selectedWindowMeta?.eligible)"
                :disabled="!selectedWindowMeta?.eligible"
                @change="toggleWindowEscape(selectedWindow)"
              />
              <i></i>
            </label>
          </template>

          <template v-else-if="selectedZone">
            <div class="inspector-head">
              <div>
                <span
                  class="inspector-id"
                  :style="{
                    background: getCombustiblePreset(selectedZone.tag).fillAlpha,
                    color: getCombustiblePreset(selectedZone.tag).color,
                  }"
                >{{ selectedZone.id }}</span>
                <b>{{ selectedZone.width.toFixed(1) }}×{{ selectedZone.depth.toFixed(1) }}m</b>
              </div>
              <span class="status-pill modified">
                火势 {{ selectedZone.fireBoost.toFixed(2) }}x · 烟毒 {{ selectedZone.smokeBoost.toFixed(2) }}x
              </span>
            </div>
            <div class="role-grid" style="margin-top:6px;">
              <button
                v-for="preset in COMBUSTIBLE_TAG_PRESETS"
                :key="preset.tag"
                type="button"
                class="role-btn"
                :class="{ active: selectedZone.tag === preset.tag }"
                @click="setZoneTag(selectedZone, preset.tag)"
              >
                {{ preset.shortLabel }}
              </button>
            </div>
            <label class="exit-switch">
              <span>作为物理障碍物（人员绕行该家具区域）</span>
              <input type="checkbox" :checked="selectedZone.isObstacle" @change="toggleZoneObstacle(selectedZone)" />
              <i></i>
            </label>
            <div class="inspector-actions">
              <button type="button" class="disable-btn" style="flex:1;justify-content:center;" @click="deleteZone(selectedZone.id)">
                <Trash2 :size="13" />删除此家具/可燃标注
              </button>
            </div>
          </template>

          <template v-else-if="selectedWall">
            <div class="inspector-head">
              <div>
                <span class="inspector-id" :class="{ disabled: isWallDisabled(selectedWall) }">{{ selectedWall.id }}</span>
                <b>长 {{ wallLengthMeters(selectedWall, plan?.graph?.edges ?? []).toFixed(2) }}m · {{ selectedWall.source === 'manual' ? '人工补画' : '自动识别' }}</b>
              </div>
              <span class="status-pill" :class="selectedWall.status || 'auto'">
                {{ isWallDisabled(selectedWall) ? '已停用' : selectedWall.isOuter ? '外墙' : '内墙' }}
              </span>
            </div>
            <div class="door-material-row" style="margin-top:6px;">
              <span>墙体类型</span>
              <div class="material-pills" style="grid-template-columns: repeat(3, 1fr);">
                <button
                  v-for="mat in (['masonry', 'fire_wall', 'partition'] as const)"
                  :key="mat"
                  type="button"
                  :class="{ active: (selectedWall.wallMaterial || 'masonry') === mat }"
                  @click="setWallMaterial(selectedWall, mat)"
                >{{ WALL_MATERIAL_LABEL[mat] }}</button>
              </div>
            </div>
            <div class="wall-dims-row">
              <label>
                <span>墙厚(m)</span>
                <input
                  type="number"
                  step="0.02"
                  min="0.06"
                  max="0.8"
                  :value="selectedWall.thickness"
                  @change="updateWallDimensions(selectedWall, Number(($event.target as HTMLInputElement).value), selectedWall.height ?? 3.0)"
                />
              </label>
              <label>
                <span>墙高(m)</span>
                <input
                  type="number"
                  step="0.1"
                  min="1.5"
                  max="8.0"
                  :value="selectedWall.height ?? 3.0"
                  @change="updateWallDimensions(selectedWall, selectedWall.thickness, Number(($event.target as HTMLInputElement).value))"
                />
              </label>
            </div>
            <label class="exit-switch">
              <span>标记为建筑外墙（影响外墙识别与 3D 着色）</span>
              <input type="checkbox" :checked="selectedWall.isOuter" @change="toggleWallOuter(selectedWall)" />
              <i></i>
            </label>
            <div class="inspector-actions">
              <button
                type="button"
                class="ghost-btn"
                title="自动正交规整并吸附至邻近墙端点/墙面"
                @click="alignSelectedWall(selectedWall)"
              >
                对齐邻墙
              </button>
              <button
                type="button"
                class="disable-btn"
                :class="{ active: isWallDisabled(selectedWall) }"
                style="flex:1;justify-content:center;"
                @click="toggleWallDisabled(selectedWall)"
              >
                <Ban :size="13" />{{ isWallDisabled(selectedWall) ? '恢复启用此墙' : '停用误识别墙' }}
              </button>
              <button
                v-if="selectedWall.source === 'manual'"
                type="button"
                class="disable-btn"
                @click="deleteManualWall(selectedWall.id)"
              >
                <Trash2 :size="13" />删除
              </button>
            </div>
          </template>

          <template v-else-if="selectedRoom">
            <div class="inspector-head">
              <div>
                <span class="inspector-id">房间 #{{ selectedRoom.id }}</span>
                <b>净面积 {{ (selectedRoom.area ?? 0).toFixed(2) }} m²</b>
              </div>
              <span class="status-pill confirmed">{{ selectedRoom.doorIds?.length ?? 0 }} 扇门</span>
            </div>
            <input
              class="note-input"
              type="text"
              style="margin-top:8px;"
              :value="selectedRoom.label"
              placeholder="输入房间名称，如：主卧 / 楼梯前室"
              @change="updateRoomLabel(selectedRoom, ($event.target as HTMLInputElement).value)"
            />
            <div v-if="selectedRoom.doorIds?.length" class="room-doors-row">
              <span>关联门：</span>
              <button
                v-for="did in selectedRoom.doorIds"
                :key="did"
                type="button"
                class="mini-door-chip"
                @click="selectDoor(did, true)"
              >
                {{ did }}
              </button>
            </div>
          </template>

          <div v-else class="inspector-empty">
            <MousePointer2 :size="18" />
            <span>点击左侧平面图或下方滚轮清单中的门、窗、房间，即可逐一核对、停用或调整属性。</span>
          </div>
        </section>

        <!-- 固定高度内滚轮列表切换卡（不再撑破页面） -->
        <section class="panel list-panel">
          <div class="tab-bar" role="tablist">
            <button type="button" role="tab" :aria-selected="activeTab === 'doors'" :class="{ active: activeTab === 'doors' }" @click="activeTab = 'doors'">
              门({{ doors.length }})
            </button>
            <button type="button" role="tab" :aria-selected="activeTab === 'windows'" :class="{ active: activeTab === 'windows' }" @click="activeTab = 'windows'">
              窗({{ windows.length }})
            </button>
            <button type="button" role="tab" :aria-selected="activeTab === 'walls'" :class="{ active: activeTab === 'walls' }" @click="activeTab = 'walls'">
              墙({{ activeWallCount }})
            </button>
            <button type="button" role="tab" :aria-selected="activeTab === 'zones'" :class="{ active: activeTab === 'zones' }" @click="activeTab = 'zones'">
              家具({{ zones.length }})
            </button>
            <button type="button" role="tab" :aria-selected="activeTab === 'rooms'" :class="{ active: activeTab === 'rooms' }" @click="activeTab = 'rooms'">
              房({{ rooms.length }})
            </button>
            <button type="button" role="tab" :aria-selected="activeTab === 'layers'" :class="{ active: activeTab === 'layers' }" @click="activeTab = 'layers'">
              <Layers :size="12" />
            </button>
          </div>

          <div v-if="activeTab === 'doors'" class="tab-body">
            <div class="filter-bar">
              <button type="button" :class="{ active: doorFilter === 'all' }" @click="doorFilter = 'all'">全部</button>
              <button type="button" :class="{ active: doorFilter === 'stair_exit' }" @click="doorFilter = 'stair_exit'">出口 ({{ roleStats.stair_exit + roleStats.building_exit }})</button>
              <button type="button" :class="{ active: doorFilter === 'pending' }" @click="doorFilter = 'pending'">待审 ({{ roleStats.total - roleStats.reviewed }})</button>
              <button v-if="roleStats.disabled" type="button" :class="{ active: doorFilter === 'disabled' }" @click="doorFilter = 'disabled'">停用 ({{ roleStats.disabled }})</button>
            </div>
            <div class="scroll-list" tabindex="0" aria-label="门清单滚轮列表">
              <button
                v-for="door in filteredDoors"
                :key="door.id"
                type="button"
                class="list-item"
                :class="{ active: door.id === selectedDoorId, muted: isDoorDisabled(door) }"
                @click="selectDoor(door.id, true)"
              >
                <span class="role-dot" :class="isDoorDisabled(door) ? 'disabled' : roleOf(door)"></span>
                <div class="item-main">
                  <b>{{ door.id }} · {{ isDoorDisabled(door) ? '已停用' : ROLE_LABEL[roleOf(door)] }}</b>
                  <small>{{ door.width.toFixed(2) }}m · {{ door.stairId ? `楼梯 ${door.stairId}` : door.elevatorId ? `电梯 ${door.elevatorId}` : door.connectedRoomIds?.length ? `房间 ${door.connectedRoomIds.join(',')}` : motionLabel(door.doorMotion) }}</small>
                </div>
                <span class="item-status" :class="door.status">
                  {{ door.status === 'disabled' ? '停' : door.status === 'auto' ? '待审' : door.status === 'confirmed' ? '✓' : '改' }}
                </span>
              </button>
            </div>
            <div class="list-foot-action">
              <button type="button" class="batch-confirm-btn" @click="confirmAllAuto">
                <CheckCircle2 :size="14" />全部标记为已确认
              </button>
            </div>
          </div>

          <div v-else-if="activeTab === 'windows'" class="tab-body">
            <div class="scroll-list" tabindex="0" aria-label="窗户清单滚轮列表">
              <button
                v-for="win in windows"
                :key="win.id"
                type="button"
                class="list-item"
                :class="{ active: win.id === selectedWindowId, muted: !windowEligibilityMap.get(win.id)?.eligible }"
                @click="selectWindow(win.id, true)"
              >
                <span
                  class="role-dot"
                  :class="!windowEligibilityMap.get(win.id)?.eligible ? 'disabled' : win.usableForEscape ? 'window-escape' : 'window-normal'"
                ></span>
                <div class="item-main">
                  <b>
                    {{ win.id }} · {{ !windowEligibilityMap.get(win.id)?.eligible ? '不符合破窗条件' : win.usableForEscape ? '已设破窗逃生' : '合标外窗（可勾选）' }}
                  </b>
                  <small>
                    {{ windowEligibilityMap.get(win.id)?.reason ?? `宽 ${win.width.toFixed(2)}m · 窗台 ${(win.sillHeight ?? 0.9).toFixed(2)}m` }}
                  </small>
                </div>
                <span
                  class="item-status"
                  :class="!windowEligibilityMap.get(win.id)?.eligible ? 'disabled' : win.usableForEscape ? 'modified' : 'auto'"
                >
                  <Lock v-if="!windowEligibilityMap.get(win.id)?.eligible" :size="10" />
                  <template v-else>{{ win.usableForEscape ? '破窗' : '可选' }}</template>
                </span>
              </button>
            </div>
          </div>

          <div v-else-if="activeTab === 'walls'" class="tab-body">
            <div class="filter-bar">
              <button type="button" :class="{ active: wallFilter === 'all' }" @click="wallFilter = 'all'">全部 ({{ walls.length }})</button>
              <button type="button" :class="{ active: wallFilter === 'outer' }" @click="wallFilter = 'outer'">外墙</button>
              <button type="button" :class="{ active: wallFilter === 'manual' }" @click="wallFilter = 'manual'">人工 ({{ manualWallCount }})</button>
              <button v-if="disabledWallCount" type="button" :class="{ active: wallFilter === 'disabled' }" @click="wallFilter = 'disabled'">停用 ({{ disabledWallCount }})</button>
            </div>
            <div class="scroll-list" tabindex="0" aria-label="墙体清单滚轮列表">
              <button
                v-for="wall in filteredWalls"
                :key="wall.id"
                type="button"
                class="list-item"
                :class="{ active: wall.id === selectedWallId, muted: isWallDisabled(wall) }"
                @click="selectWall(wall.id, true)"
              >
                <span class="role-dot" :style="{ background: isWallDisabled(wall) ? '#94a3b8' : wall.source === 'manual' ? '#0284c7' : wall.isOuter ? '#2c526b' : '#3f6d8c' }" />
                <div class="item-main">
                  <b>{{ wall.id }} · {{ isWallDisabled(wall) ? '已停用' : wall.isOuter ? '外墙' : '内墙' }}</b>
                  <small>长 {{ wallLengthMeters(wall, plan?.graph?.edges ?? []).toFixed(2) }}m · 厚 {{ wall.thickness.toFixed(2) }}m · {{ wall.source === 'manual' ? '人工补画' : (wall.method || '自动') }}</small>
                </div>
                <span class="item-status" :class="wall.status || 'auto'">
                  {{ isWallDisabled(wall) ? '停' : wall.source === 'manual' ? '补' : wall.status === 'modified' ? '改' : '自' }}
                </span>
              </button>
            </div>
          </div>

          <div v-else-if="activeTab === 'zones'" class="tab-body">
            <div class="scroll-list" tabindex="0" aria-label="家具可燃区滚轮列表">
              <div v-if="!zones.length" class="empty-zone-tip">
                暂未框选家具/可燃区域。可在左侧画布上方选择“沙发床铺 / 木质柜桌 / 厨房灶台”等标签并拖拽框选。
              </div>
              <button
                v-for="zone in zones"
                :key="zone.id"
                type="button"
                class="list-item"
                :class="{ active: zone.id === selectedZoneId }"
                @click="selectZone(zone.id, true)"
              >
                <span class="role-dot" :style="{ background: getCombustiblePreset(zone.tag).color }" />
                <div class="item-main">
                  <b>{{ zone.id }} · {{ zone.label }}</b>
                  <small>{{ zone.width.toFixed(1) }}×{{ zone.depth.toFixed(1) }}m · 火{{ zone.fireBoost.toFixed(1) }}x · {{ zone.isObstacle ? '阻挡通行' : '可跨越' }}</small>
                </div>
                <span class="item-status modified">{{ zone.isObstacle ? '障碍' : '地铺' }}</span>
              </button>
            </div>
            <div v-if="zones.length" class="list-foot-action">
              <button type="button" class="batch-confirm-btn" style="border-color:#fecaca;background:#fef2f2;color:#b91c1c;" @click="clearAllZones">
                <Trash2 :size="13" />清空全部家具标注 ({{ zones.length }})
              </button>
            </div>
          </div>

          <div v-else-if="activeTab === 'rooms'" class="tab-body">
            <div class="scroll-list" tabindex="0" aria-label="房间清单滚轮列表">
              <button
                v-for="room in rooms"
                :key="room.id ?? room.label"
                type="button"
                class="list-item"
                :class="{ active: room.id === selectedRoomId }"
                @click="room.id !== undefined && selectRoom(room.id, true)"
              >
                <span class="role-dot room"></span>
                <div class="item-main">
                  <b>#{{ room.id }} {{ room.label }}</b>
                  <small>净面积 {{ (room.area ?? 0).toFixed(2) }} m² · {{ room.doorIds?.length ?? 0 }} 扇关联门</small>
                </div>
              </button>
            </div>
          </div>

          <div v-else class="tab-body layers-body">
            <div class="display-setting">
              <label><span>原始图纸线</span><input v-model="layers.showRaw" type="checkbox" /><i></i></label>
              <label><span>原图家具参考底图</span><input v-model="layers.showFurnitureRef" type="checkbox" /><i></i></label>
              <label><span>已标注可燃区 ({{ zones.length }})</span><input v-model="layers.showCombustibles" type="checkbox" /><i></i></label>
              <label><span>墙体</span><input v-model="layers.showWalls" type="checkbox" /><i></i></label>
              <label><span>门（含楼梯口/停用门）</span><input v-model="layers.showDoors" type="checkbox" /><i></i></label>
              <label><span>窗（{{ windowCount }} 扇）</span><input v-model="layers.showWindows" type="checkbox" /><i></i></label>
              <label v-if="stairs.length"><span>疏散楼梯（{{ stairs.length }} 部）</span><input v-model="layers.showStairs" type="checkbox" /><i></i></label>
              <label v-if="elevators.length"><span>电梯井（禁乘，{{ elevators.length }} 部）</span><input v-model="layers.showElevators" type="checkbox" /><i></i></label>
              <label><span>开口缺口</span><input v-model="layers.showOpenings" type="checkbox" /><i></i></label>
              <label><span>房间区域</span><input v-model="layers.showRooms" type="checkbox" /><i></i></label>
            </div>
            <div class="legend-grid">
              <span><i style="background:#059669" />楼梯出口</span>
              <span><i style="background:#f59e0b" />房间门</span>
              <span><i style="background:#22c55e" />安全出口</span>
              <span><i style="background:#94a3b8" />已停用门</span>
              <span><i style="background:#7dd3fc" />普通窗</span>
              <span><i style="background:#fb923c" />破窗逃生</span>
            </div>
            <div v-if="planWarnings.length" class="plan-warning-list">
              <div v-for="warning in planWarnings" :key="warning"><AlertTriangle :size="14" /><span>{{ warning }}</span></div>
            </div>
          </div>
        </section>

        <!-- 底部导出与跳转（始终固定在底端） -->
        <section class="panel sidebar-cta">
          <div class="save-hint" role="status" aria-live="polite">
            <CheckCircle2 :size="14" />
            <span>{{ saveNotice || (cloudBuildingId ? '审核修改实时保存本地并同步数据库' : '审核修改实时保存到本地仓库') }}</span>
          </div>
          <div class="cta-row">
            <button type="button" class="secondary-cta" @click="exportAuditJson"><FileJson :size="15" />导出</button>
            <RouterLink to="/simulation" class="secondary-cta sim-cta">2D 模拟</RouterLink>
            <RouterLink to="/building" class="primary-button">3D 模型 <ArrowRight :size="15" /></RouterLink>
          </div>
        </section>
      </aside>
    </div>
  </div>
</template>

<style scoped>
/* 锁定工作台到一屏高度，防止展开列表撑坏整体布局 */
.plan-workbench-layout {
  flex: 1 1 0;
  min-height: 0;
  height: 0;
  overflow: hidden;
  display: grid;
  grid-template-columns: minmax(0, 1fr) clamp(330px, 24vw, 400px);
  grid-template-rows: minmax(0, 1fr);
  gap: 12px;
  align-items: stretch;
}
.model-panel { display: flex; flex-direction: column; min-height: 0; height: 100%; overflow: hidden; }
.plan-stage { position: relative; flex: 1 1 0; height: 0; min-height: 0; border-top: 1px solid var(--color-border); background: #fff; }
.focus-legend-pill { position: absolute; top: 10px; right: 12px; display: inline-flex; flex-wrap: wrap; align-items: center; gap: 9px; padding: 5px 10px; border-radius: 6px; background: rgba(255, 255, 255, 0.94); border: 1px solid #cbd5e1; box-shadow: 0 2px 8px rgba(15, 23, 42, 0.08); font-size: 11px; color: #334155; pointer-events: none; }
.focus-legend-pill b { color: #0f172a; font-weight: 700; }
.focus-legend-pill span { display: inline-flex; align-items: center; gap: 4px; }
.focus-legend-pill i { width: 9px; height: 9px; border-radius: 2px; display: inline-block; }
.focus-toggle-btn { margin-left: auto; border-color: #93c5fd !important; }
.plan-statusbar { flex-shrink: 0; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; padding: 6px 14px; border-top: 1px solid var(--color-border); color: #475569; font-size: 11px; background: #f8fafc; }
.plan-statusbar > span { display: inline-flex; align-items: center; gap: 6px; }
.statusbar-metrics { display: inline-flex; flex-wrap: wrap; gap: 10px; font-family: var(--font-mono); color: #334155; }
.viewer-tools .audit-export-btn { width: auto; padding: 0 11px; gap: 5px; color: #1d4ed8; border-color: #bfdbfe; background: #eff6ff; font-size: 12px; font-weight: 600; }
.viewer-tools .audit-export-btn:hover { background: #dbeafe; border-color: #93c5fd; }

.plan-sidebar { display: flex; flex-direction: column; gap: 7px; min-height: 0; height: 100%; overflow: hidden; }

.audit-summary { padding: 8px 11px; flex-shrink: 0; }
.audit-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 12px; }
.audit-head > div { display: flex; align-items: center; gap: 6px; color: #2563eb; }
.audit-head b { color: #0f172a; }
.audit-pct { padding: 1px 6px; border-radius: 4px; background: #eff6ff; color: #1d4ed8; font: 600 11px var(--font-mono); }
.floor-select { display: inline-flex; align-items: center; gap: 5px; font-size: 11px; color: #475569; }
.floor-select select { height: 22px; padding: 0 6px; border: 1px solid var(--color-border); border-radius: 4px; background: #fff; color: #0f172a; font-size: 11px; cursor: pointer; }
.audit-progress-track { height: 4px; margin: 5px 0; border-radius: 3px; background: #e2e8f0; overflow: hidden; }
.audit-progress-track i { display: block; height: 100%; background: linear-gradient(90deg, #2563eb, #10b981); transition: width .2s ease; }
.audit-pills-line { display: grid; grid-template-columns: repeat(4, 1fr); gap: 5px; }
.audit-pills-line span { display: flex; align-items: center; justify-content: space-between; padding: 2px 6px; border-radius: 4px; font-size: 10px; font-weight: 500; }
.audit-pills-line b { font-family: var(--font-mono); font-size: 11px; }
.pill-stair { background: #ecfdf5; color: #065f46; border: 1px solid #a7f3d0; }
.pill-room { background: #fffbeb; color: #92400e; border: 1px solid #fde68a; }
.pill-exit { background: #f0fdf4; color: #166534; border: 1px solid #bbf7d0; }
.pill-elev { background: #fff7ed; color: #c2410c; border: 1px solid #fed7aa; }

.review-inspector { padding: 8px 11px; flex-shrink: 0; }
.inspector-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.inspector-head > div { display: flex; align-items: center; gap: 6px; }
.head-right { display: flex; align-items: center; gap: 5px; }
.step-arrows { display: inline-flex; gap: 3px; }
.step-arrows button { width: 22px; height: 22px; display: grid; place-items: center; border: 1px solid var(--color-border); border-radius: 4px; background: #fff; color: #475569; cursor: pointer; }
.step-arrows button:hover { background: #eff6ff; color: #1d4ed8; border-color: #93c5fd; }
.inspector-id { padding: 2px 7px; border-radius: 4px; background: #eff6ff; color: #1d4ed8; font: 700 12px var(--font-mono); }
.inspector-id.window-id { background: #fff7ed; color: #c2410c; }
.inspector-id.disabled { background: #f1f5f9; color: #64748b; text-decoration: line-through; }
.inspector-head b { color: #1e293b; font-size: 11px; }
.status-pill { padding: 2px 6px; border-radius: 4px; font-size: 10px; font-weight: 600; }
.status-pill.auto { background: #fef3c7; color: #92400e; }
.status-pill.confirmed { background: #dcfce7; color: #065f46; }
.status-pill.modified { background: #dbeafe; color: #1d4ed8; }
.status-pill.disabled { background: #f1f5f9; color: #475569; }
.inspector-context { margin: 4px 0 6px; color: #475569; font-size: 11px; line-height: 1.35; }

.role-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 4px; margin-bottom: 6px; }
.role-btn { min-height: 26px; padding: 0 5px; border: 1px solid var(--color-border); border-radius: 5px; background: #fff; color: #475569; font-size: 11px; font-weight: 500; cursor: pointer; transition: .14s ease; }
.role-btn:hover { border-color: #93c5fd; color: #1d4ed8; background: #f8fbff; }
.role-btn.active { border-color: #2563eb; background: #eff6ff; color: #1d4ed8; font-weight: 600; }

.exit-switch { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 6px; padding: 4px 8px; border: 1px solid #e2e8f0; border-radius: 5px; background: #f8fafc; color: #334155; font-size: 11px; cursor: pointer; }
.exit-switch.locked { opacity: .65; cursor: not-allowed; background: #f1f5f9; }
.exit-switch input { display: none; }
.exit-switch i { position: relative; width: 30px; height: 17px; border-radius: 10px; background: #cbd5e1; transition: .16s; flex-shrink: 0; }
.exit-switch i::after { content: ""; position: absolute; top: 3px; left: 3px; width: 11px; height: 11px; border-radius: 50%; background: #fff; transition: .16s; }
.exit-switch input:checked + i { background: #10b981; }
.exit-switch input:checked + i::after { left: 16px; }

.note-input { width: 100%; height: 28px; margin-bottom: 6px; padding: 0 8px; border: 1px solid var(--color-border-strong); border-radius: 5px; color: #0f172a; font-size: 11px; background: #fff; }
.note-input:focus { border-color: #2563eb; outline: 2px solid rgba(37, 99, 235, .2); outline-offset: 1px; }

.inspector-actions { display: flex; gap: 5px; }
.confirm-btn { flex: 1; min-height: 30px; font-size: 11px; padding: 0 8px; }
.revoke-btn { flex: 1; min-height: 30px; display: inline-flex; align-items: center; justify-content: center; gap: 4px; padding: 0 8px; border: 1px solid #fde68a; border-radius: 6px; background: #fffbeb; color: #92400e; font-size: 11px; font-weight: 600; cursor: pointer; }
.revoke-btn:hover { background: #fef3c7; }
.disable-btn { min-height: 30px; display: inline-flex; align-items: center; gap: 3px; padding: 0 9px; border: 1px solid #fecaca; border-radius: 6px; background: #fff; color: #b91c1c; font-size: 11px; font-weight: 500; cursor: pointer; }
.disable-btn:hover { background: #fef2f2; }
.disable-btn.active { border-color: #bbf7d0; background: #f0fdf4; color: #065f46; }
.ghost-btn { min-height: 30px; display: inline-flex; align-items: center; gap: 3px; padding: 0 9px; border: 1px solid var(--color-border); border-radius: 6px; background: #fff; color: #475569; font-size: 11px; cursor: pointer; }
.ghost-btn:hover { background: #f8fafc; border-color: #cbd5e1; color: #0f172a; }
.room-doors-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; color: #475569; font-size: 11px; }
.mini-door-chip { padding: 3px 8px; border: 1px solid #bfdbfe; border-radius: 4px; background: #eff6ff; color: #1d4ed8; font: 600 11px var(--font-mono); cursor: pointer; }
.inspector-empty { min-height: 54px; display: flex; align-items: center; gap: 10px; color: #64748b; font-size: 11px; line-height: 1.5; }
.inspector-empty svg { color: #2563eb; flex-shrink: 0; }

/* 内部滚轮清单面板：严格限制高度，仅此区域支持滚轮滑动 */
.combustible-toolbar { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; padding: 6px 12px; border-bottom: 1px solid var(--color-border); background: #f8fafc; flex-shrink: 0; }
.toolbar-divider { width: 1px; height: 14px; background: #cbd5e1; margin: 0 2px; }
.toolbar-hint { display: inline-flex; align-items: center; gap: 3px; font-size: 11px; font-weight: 600; color: #475569; }
.tag-mode-btn { display: inline-flex; align-items: center; gap: 4px; height: 24px; padding: 0 8px; border: 1px solid var(--color-border); border-radius: 5px; background: #fff; color: #475569; font-size: 11px; font-weight: 500; cursor: pointer; transition: .12s ease; }
.tag-mode-btn:hover { border-color: #93c5fd; color: #0f172a; }
.tag-mode-btn.active { border-color: #2563eb; background: #eff6ff; color: #1d4ed8; font-weight: 600; }
.tag-mode-btn i { width: 8px; height: 8px; border-radius: 2px; display: inline-block; }
.wall-tool-btn.active { border-color: #0284c7; background: #f0f9ff; color: #0369a1; }

.wall-dims-row { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-bottom: 6px; }
.wall-dims-row label { display: flex; align-items: center; justify-content: space-between; gap: 6px; padding: 3px 7px; border: 1px solid var(--color-border); border-radius: 5px; background: #fff; font-size: 11px; color: #475569; }
.wall-dims-row input { width: 58px; height: 22px; padding: 0 4px; border: 1px solid #cbd5e1; border-radius: 4px; font: 600 11px var(--font-mono); color: #0f172a; text-align: right; }

.door-material-row { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 6px; font-size: 11px; color: #475569; }
.material-pills { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; }
.material-pills button { min-height: 24px; padding: 0 7px; border: 1px solid var(--color-border); border-radius: 5px; background: #fff; color: #475569; font-size: 10px; font-weight: 500; cursor: pointer; }
.material-pills button.active { border-color: #0284c7; background: #f0f9ff; color: #0369a1; font-weight: 600; }
.empty-zone-tip { padding: 14px 10px; color: #64748b; font-size: 11px; line-height: 1.6; text-align: center; }

.list-panel { flex: 1 1 0; height: 0; min-height: 110px; display: flex; flex-direction: column; overflow: hidden; }
.tab-bar { display: grid; grid-template-columns: repeat(5, 1fr) 36px; border-bottom: 1px solid var(--color-border); background: #f8fafc; flex-shrink: 0; }
.tab-bar button { min-height: 32px; padding: 0 2px; display: inline-flex; align-items: center; justify-content: center; gap: 2px; border: 0; border-bottom: 2px solid transparent; background: transparent; color: #64748b; font-size: 10.5px; font-weight: 600; cursor: pointer; white-space: nowrap; }
.tab-bar button.active { color: #1d4ed8; border-bottom-color: #2563eb; background: #fff; }
.tab-body { flex: 1 1 0; height: 0; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }
.filter-bar { display: flex; gap: 5px; padding: 6px 10px 3px; flex-shrink: 0; flex-wrap: wrap; }
.filter-bar button { min-height: 23px; padding: 0 8px; border: 1px solid var(--color-border); border-radius: 4px; background: #fff; color: #64748b; font-size: 11px; cursor: pointer; }
.filter-bar button.active { border-color: #93c5fd; background: #eff6ff; color: #1d4ed8; font-weight: 600; }

.scroll-list {
  flex: 1 1 0;
  height: 0;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 5px 10px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  scrollbar-width: thin;
}
.list-item { width: 100%; display: flex; align-items: center; gap: 9px; padding: 7px 9px; border: 1px solid #edf2f7; border-radius: 6px; background: #fff; text-align: left; cursor: pointer; transition: .12s ease; flex-shrink: 0; }
.list-item:hover { background: #f8fbff; border-color: #cbd5e1; }
.list-item.active { background: #eff6ff; border-color: #93c5fd; }
.list-item.muted { opacity: .68; background: #f8fafc; }
.role-dot { width: 9px; height: 9px; border-radius: 2px; flex-shrink: 0; background: #f59e0b; }
.role-dot.stair_exit { background: #059669; }
.role-dot.building_exit { background: #22c55e; }
.role-dot.elevator_door { background: #92400e; }
.role-dot.passage { background: #94a3b8; }
.role-dot.disabled { background: #94a3b8; }
.role-dot.room { background: #2563eb; }
.role-dot.window-normal { background: #38bdf8; }
.role-dot.window-escape { background: #ea580c; }
.item-main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.item-main b { color: #1e293b; font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.item-main small { color: #64748b; font-size: 10px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.item-status { display: inline-flex; align-items: center; gap: 2px; padding: 2px 6px; border-radius: 4px; font-size: 10px; font-weight: 600; flex-shrink: 0; }
.item-status.auto { background: #fef3c7; color: #92400e; }
.item-status.confirmed { background: #dcfce7; color: #065f46; }
.item-status.modified { background: #dbeafe; color: #1d4ed8; }
.item-status.disabled { background: #e2e8f0; color: #475569; }
.list-foot-action { padding: 6px 10px 7px; border-top: 1px solid #edf1f5; flex-shrink: 0; }
.batch-confirm-btn { width: 100%; min-height: 30px; display: inline-flex; align-items: center; justify-content: center; gap: 5px; border: 1px solid #bbf7d0; border-radius: 5px; background: #f0fdf4; color: #065f46; font-size: 11px; font-weight: 600; cursor: pointer; }
.batch-confirm-btn:hover { background: #dcfce7; }

.layers-body { overflow-y: auto; padding-bottom: 10px; }
.layers-body .display-setting label { cursor: pointer; min-height: 34px; }
.legend-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; padding: 8px 14px; border-top: 1px solid #edf1f5; font-size: 11px; color: #475569; }
.legend-grid span { display: inline-flex; align-items: center; gap: 5px; }
.legend-grid i { width: 11px; height: 7px; border-radius: 2px; display: inline-block; }
.plan-warning-list { display: flex; flex-direction: column; gap: 6px; padding: 8px 14px; border-top: 1px solid #edf1f5; }
.plan-warning-list > div { display: flex; align-items: flex-start; gap: 6px; color: #b45309; font-size: 11px; line-height: 1.45; }
.plan-warning-list svg { flex-shrink: 0; margin-top: 2px; }

.sidebar-cta { padding: 9px 11px; flex-shrink: 0; }
.save-hint { display: flex; align-items: center; gap: 6px; margin-bottom: 7px; color: #047857; font-size: 11px; }
.cta-row { display: grid; grid-template-columns: auto auto 1fr; gap: 6px; }
.secondary-cta { min-height: 34px; display: inline-flex; align-items: center; justify-content: center; gap: 4px; padding: 0 10px; border: 1px solid #bfdbfe; border-radius: 6px; background: #eff6ff; color: #1d4ed8; font-size: 11px; font-weight: 600; cursor: pointer; }
.secondary-cta:hover { background: #dbeafe; }
.secondary-cta.sim-cta { border-color: #a7f3d0; background: #ecfdf5; color: #047857; }
.secondary-cta.sim-cta:hover { background: #d1fae5; }
.cta-row .primary-button { min-height: 34px; font-size: 12px; padding: 0 10px; }

.plan-empty { min-height: 320px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px; color: #64748b; text-align: center; }
.plan-empty b { color: #334155; font-size: 14px; }
.plan-empty p { margin: 0; max-width: 440px; font-size: 12px; line-height: 1.7; }
.plan-empty svg { color: #2563eb; }

@media (max-width: 1024px) {
  .plan-workbench-layout { grid-template-columns: 1fr; grid-template-rows: auto auto; height: auto; }
  .plan-stage { height: 440px; }
  .plan-sidebar { height: auto; overflow: visible; }
  .list-panel { max-height: 360px; }
}
</style>

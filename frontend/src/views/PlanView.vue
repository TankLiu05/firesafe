<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  AlertTriangle, ArrowRight, Check, CheckCircle2, ChevronDown, ClipboardCheck, DoorOpen,
  Download, FileJson, Layers, Maximize2, MousePointer2, RotateCcw, ZoomIn, ZoomOut,
} from 'lucide-vue-next'
import SectionTitle from '../components/SectionTitle.vue'
import StepNav from '../components/StepNav.vue'
import PlanCanvas from '../components/PlanCanvas.vue'
import { cloudBuildingId, importedBuildingModel, importedFileName, persistImportedDrawing } from '../stores/cad-import'
import { saveBuildingPlan } from '../services/building-api'
import type { DoorRole, PlanDoorElement, PlanPoint, PlanRoomElement } from '../types/building-model'
import { isSemanticModelV2 } from '../types/building-model'

type SidebarTab = 'doors' | 'rooms' | 'layers'
type DoorFilter = 'all' | 'stair_exit' | 'room_door' | 'pending'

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
const selectedDoorId = ref<string | null>(null)
const selectedRoomId = ref<number | null>(null)
const saveNotice = ref('')

const layers = ref({
  showRaw: true,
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

const doors = computed(() => plan.value?.doors ?? [])
const rooms = computed(() => plan.value?.rooms ?? [])
const stairs = computed(() => plan.value?.stairs ?? [])
const elevators = computed(() => plan.value?.elevators ?? [])
const windowCount = computed(() => plan.value?.windows.length ?? 0)
const planWarnings = computed(() => plan.value?.warnings ?? [])

const roleOf = (door: PlanDoorElement): DoorRole => door.doorRole ?? (door.isExit ? 'building_exit' : 'room_door')

const roleStats = computed(() => {
  const counts: Record<DoorRole, number> = {
    stair_exit: 0,
    room_door: 0,
    building_exit: 0,
    elevator_door: 0,
    passage: 0,
  }
  let reviewed = 0
  doors.value.forEach((door) => {
    counts[roleOf(door)] += 1
    if (door.status === 'confirmed' || door.status === 'modified') reviewed += 1
  })
  return { ...counts, total: doors.value.length, reviewed }
})

const reviewProgress = computed(() => (
  roleStats.value.total ? Math.round((roleStats.value.reviewed / roleStats.value.total) * 100) : 0
))

const filteredDoors = computed(() => doors.value.filter((door) => {
  const role = roleOf(door)
  if (doorFilter.value === 'stair_exit') return role === 'stair_exit' || role === 'building_exit'
  if (doorFilter.value === 'room_door') return role === 'room_door'
  if (doorFilter.value === 'pending') return door.status === 'auto'
  return true
}))

const DOOR_PREVIEW_COUNT = 6
const doorsExpanded = ref(false)
const visibleDoors = computed(() => (
  doorsExpanded.value ? filteredDoors.value : filteredDoors.value.slice(0, DOOR_PREVIEW_COUNT)
))
watch(doorFilter, () => { doorsExpanded.value = false })

const selectedDoor = computed(() => doors.value.find((door) => door.id === selectedDoorId.value) ?? null)
const selectedRoom = computed(() => rooms.value.find((room) => room.id === selectedRoomId.value) ?? null)

watch(
  doors,
  (list) => {
    if (!list.length) {
      selectedDoorId.value = null
      return
    }
    if (!selectedDoorId.value || !list.some((door) => door.id === selectedDoorId.value)) {
      const priority = list.find((door) => roleOf(door) === 'stair_exit') ?? list[0]
      selectedDoorId.value = priority.id
    }
  },
  { immediate: true },
)

const roomNameById = (roomId: number) => {
  const room = rooms.value.find((item) => item.id === roomId)
  return room ? `${room.label} #${room.id}` : `房间 #${roomId}`
}

const doorContextText = (door: PlanDoorElement) => {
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
  status === 'confirmed' ? '已确认' : status === 'modified' ? '已修改' : '待审核'
)

let noticeTimer = 0
const notifySaved = (text: string) => {
  saveNotice.value = text
  window.clearTimeout(noticeTimer)
  noticeTimer = window.setTimeout(() => { saveNotice.value = '' }, 2400)
}

async function commitPlanChanges(notice = '审核记录已保存到本地模型') {
  const current = model.value
  const sem = semantic.value
  const currentPlan = plan.value
  if (!current || !sem || !currentPlan) return

  currentPlan.graph.stats = {
    ...currentPlan.graph.stats,
    stairExitCount: roleStats.value.stair_exit,
    roomDoorCount: roleStats.value.room_door,
    buildingExitCount: roleStats.value.building_exit,
    elevatorDoorCount: roleStats.value.elevator_door,
    passageDoorCount: roleStats.value.passage,
    reviewedDoorCount: roleStats.value.reviewed,
  }

  // Sync door & room changes back into semantic arrays so 3D and exports stay consistent.
  currentPlan.doors.forEach((door, index) => {
    const target = sem.doors[index]
    if (target) {
      target.isExit = door.isExit
      target.doorRole = roleOf(door)
    }
  })
  currentPlan.rooms.forEach((room, index) => {
    const target = sem.rooms[index]
    if (target) target.label = room.label
  })

  const updated = { ...current, semantic: { ...sem, plan: { ...currentPlan } } }
  await persistImportedDrawing(updated)
  if (cloudBuildingId.value) {
    try {
      await saveBuildingPlan(cloudBuildingId.value, updated.semantic.plan, sem.source.scaleToMeters)
      notifySaved(`${notice}（已同步至数据库）`)
      return
    } catch (error) {
      console.warn('二维平面图云端同步失败，保留本地缓存：', error)
      notifySaved(`${notice}（本地已保存，云端暂未连接）`)
      return
    }
  }
  notifySaved(notice)
}

function selectDoor(doorId: string | null, centerOnCanvas = false) {
  selectedDoorId.value = doorId
  if (doorId) {
    selectedRoomId.value = null
    activeTab.value = 'doors'
    if (filteredDoors.value.findIndex((door) => door.id === doorId) >= DOOR_PREVIEW_COUNT) {
      doorsExpanded.value = true
    }
    if (centerOnCanvas) {
      const target = doors.value.find((door) => door.id === doorId)
      if (target) canvasRef.value?.focusPoint(target.x, target.z)
    }
  }
}

function selectRoom(roomId: number | null, centerOnCanvas = false) {
  selectedRoomId.value = roomId
  if (roomId !== null) {
    selectedDoorId.value = null
    activeTab.value = 'rooms'
    if (centerOnCanvas) {
      const target = rooms.value.find((room) => room.id === roomId)
      if (target?.centroid) canvasRef.value?.focusPoint(target.centroid.x, target.centroid.z)
    }
  }
}

function setDoorRole(door: PlanDoorElement, role: DoorRole) {
  const option = ROLE_OPTIONS.find((item) => item.value === role)
  door.doorRole = role
  door.isExit = option ? option.defaultExit : door.isExit
  door.status = 'modified'
  void commitPlanChanges(`已将 ${door.id} 归类为「${ROLE_LABEL[role]}」`)
}

function toggleDoorExit(door: PlanDoorElement) {
  door.isExit = !door.isExit
  door.status = 'modified'
  void commitPlanChanges(`${door.id} 已${door.isExit ? '设为逃生出口' : '取消出口标记'}`)
}

function confirmDoorAndAdvance(door: PlanDoorElement) {
  if (door.status === 'auto') door.status = 'confirmed'
  void commitPlanChanges(`已确认 ${door.id}`)
  const nextPending = doors.value.find((item) => item.id !== door.id && item.status === 'auto')
  if (nextPending) {
    selectDoor(nextPending.id, true)
  }
}

function resetDoor(door: PlanDoorElement) {
  const autoRole = door.autoRole ?? 'room_door'
  const option = ROLE_OPTIONS.find((item) => item.value === autoRole)
  door.doorRole = autoRole
  door.isExit = option ? option.defaultExit : false
  door.reviewNote = ''
  door.status = 'auto'
  void commitPlanChanges(`已还原 ${door.id} 自动识别结果`)
}

function updateDoorNote(door: PlanDoorElement, note: string) {
  door.reviewNote = note
  if (door.status === 'auto' && note.trim()) door.status = 'modified'
  void commitPlanChanges('已保存审核备注')
}

function updateRoomLabel(room: PlanRoomElement, label: string) {
  room.label = label.trim() || '房间'
  void commitPlanChanges(`已更新房间名称：${room.label}`)
}

function confirmAllAuto() {
  doors.value.forEach((door) => {
    if (door.status === 'auto') door.status = 'confirmed'
  })
  void commitPlanChanges(`已批量确认全部 ${doors.value.length} 扇门`)
}

function exportAuditJson() {
  if (!plan.value || !model.value) return
  const payload = {
    schema: 'firesafe-plan-audit@1',
    exportedAt: new Date().toISOString(),
    sourceFile: model.value.source.fileName,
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
      reviewedDoorCount: roleStats.value.reviewed,
    },
    stairs: stairs.value,
    elevators: elevators.value,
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
      status: door.status,
      width: door.width,
      doorMotion: door.doorMotion,
      x: door.x,
      z: door.z,
      connectedRoomIds: door.connectedRoomIds ?? [],
      stairId: door.stairId ?? null,
      elevatorId: door.elevatorId ?? null,
      reviewNote: door.reviewNote ?? '',
    })),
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
  if (!hoverPoint.value) return '点击门或房间核对 · 拖动平移 · 方向键移动'
  return `X ${hoverPoint.value.x.toFixed(2)} m · Z ${hoverPoint.value.z.toFixed(2)} m`
})
</script>

<template>
  <div class="page-content plan-view">
    <div class="page-heading">
      <div>
        <StepNav />
        <h2>二维平面图与人工审核</h2>
        <p>自动识别楼梯出口、房间门与电梯门并建立空间关联；支持点选核对、修正角色与导出审核数据。</p>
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
        <SectionTitle :title="modelTitle" subtitle="点击图上门或房间核对 · 滚轮/按钮缩放" tag="2D REVIEW">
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
        <div class="plan-stage">
          <PlanCanvas
            ref="canvasRef"
            :model="model"
            v-bind="layers"
            :selected-door-id="selectedDoorId"
            :selected-room-id="selectedRoomId"
            @hover="hoverPoint = $event"
            @zoom-change="zoomPercent = $event"
            @select-door="selectDoor($event, false)"
            @select-room="selectRoom($event, false)"
          />
        </div>
        <div class="plan-statusbar">
          <span><MousePointer2 :size="14" />{{ hoverText }}</span>
          <span class="statusbar-metrics">
            <span>缩放 {{ zoomPercent }}%</span>
            <span>楼梯出口 {{ roleStats.stair_exit }}</span>
            <span>房间门 {{ roleStats.room_door }}</span>
            <span v-if="roleStats.building_exit">安全出口 {{ roleStats.building_exit }}</span>
            <span>已核对 {{ roleStats.reviewed }}/{{ roleStats.total }}</span>
          </span>
        </div>
      </section>

      <aside class="plan-sidebar">
        <!-- 审核进度总览 -->
        <section class="panel audit-summary">
          <div class="audit-head">
            <div>
              <ClipboardCheck :size="17" />
              <b>门与出口审核进度</b>
            </div>
            <span class="audit-ratio">{{ roleStats.reviewed }} / {{ roleStats.total }}</span>
          </div>
          <div class="audit-progress-track" role="progressbar" :aria-valuenow="reviewProgress" aria-valuemin="0" aria-valuemax="100">
            <i :style="{ width: `${reviewProgress}%` }"></i>
          </div>
          <div class="audit-pills">
            <span class="pill-stair">楼梯出口 <b>{{ roleStats.stair_exit }}</b></span>
            <span class="pill-room">房间门 <b>{{ roleStats.room_door }}</b></span>
            <span class="pill-exit">安全出口 <b>{{ roleStats.building_exit }}</b></span>
            <span class="pill-elev">电梯门 <b>{{ roleStats.elevator_door }}</b></span>
          </div>
        </section>

        <!-- 选中项人工核对器 -->
        <section class="panel review-inspector">
          <template v-if="selectedDoor">
            <div class="inspector-head">
              <div>
                <span class="inspector-id">{{ selectedDoor.id }}</span>
                <b>{{ selectedDoor.width.toFixed(2) }} m · {{ motionLabel(selectedDoor.doorMotion) }}</b>
              </div>
              <span class="status-pill" :class="selectedDoor.status">{{ statusBadgeLabel(selectedDoor.status) }}</span>
            </div>
            <p class="inspector-context">{{ doorContextText(selectedDoor) }}</p>

            <div class="role-label">归类门角色（点击修正）</div>
            <div class="role-grid" role="group" aria-label="门角色选择">
              <button
                v-for="opt in ROLE_OPTIONS"
                :key="opt.value"
                type="button"
                class="role-btn"
                :class="{ active: roleOf(selectedDoor) === opt.value }"
                :aria-pressed="roleOf(selectedDoor) === opt.value"
                @click="setDoorRole(selectedDoor, opt.value)"
              >
                {{ opt.label }}
              </button>
            </div>

            <label class="exit-switch">
              <span>作为火场疏散有效出口（isExit）</span>
              <input type="checkbox" :checked="selectedDoor.isExit" @change="toggleDoorExit(selectedDoor)" />
              <i></i>
            </label>

            <label class="note-field">
              <span>审核备注（用于后续记录讨论）</span>
              <input
                type="text"
                :value="selectedDoor.reviewNote ?? ''"
                placeholder="例如：北侧楼梯甲级防火门 / 主卧门"
                @change="updateDoorNote(selectedDoor, ($event.target as HTMLInputElement).value)"
              />
            </label>

            <div class="inspector-actions">
              <button type="button" class="primary-button confirm-btn" @click="confirmDoorAndAdvance(selectedDoor)">
                <Check :size="15" />确认并跳下一处
              </button>
              <button type="button" class="ghost-btn" title="恢复自动识别" @click="resetDoor(selectedDoor)">
                <RotateCcw :size="14" />还原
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
            <label class="note-field">
              <span>房间名称（可修改用于后续记录）</span>
              <input
                type="text"
                :value="selectedRoom.label"
                placeholder="输入房间名称，如：主卧 / 楼梯前室"
                @change="updateRoomLabel(selectedRoom, ($event.target as HTMLInputElement).value)"
              />
            </label>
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
            <span>在左侧平面图或下方清单中点击任意门或房间，即可进行人工审核与数据记录。</span>
          </div>
        </section>

        <!-- 列表 / 图层切换卡 -->
        <section class="panel list-panel">
          <div class="tab-bar" role="tablist">
            <button type="button" role="tab" :aria-selected="activeTab === 'doors'" :class="{ active: activeTab === 'doors' }" @click="activeTab = 'doors'">
              门清单 ({{ doors.length }})
            </button>
            <button type="button" role="tab" :aria-selected="activeTab === 'rooms'" :class="{ active: activeTab === 'rooms' }" @click="activeTab = 'rooms'">
              房间 ({{ rooms.length }})
            </button>
            <button type="button" role="tab" :aria-selected="activeTab === 'layers'" :class="{ active: activeTab === 'layers' }" @click="activeTab = 'layers'">
              <Layers :size="13" />图层与图例
            </button>
          </div>

          <div v-if="activeTab === 'doors'" class="tab-body">
            <div class="filter-bar">
              <button type="button" :class="{ active: doorFilter === 'all' }" @click="doorFilter = 'all'">全部</button>
              <button type="button" :class="{ active: doorFilter === 'stair_exit' }" @click="doorFilter = 'stair_exit'">出口 ({{ roleStats.stair_exit + roleStats.building_exit }})</button>
              <button type="button" :class="{ active: doorFilter === 'room_door' }" @click="doorFilter = 'room_door'">房间门 ({{ roleStats.room_door }})</button>
              <button type="button" :class="{ active: doorFilter === 'pending' }" @click="doorFilter = 'pending'">待审 ({{ roleStats.total - roleStats.reviewed }})</button>
            </div>
            <div class="scroll-list">
              <button
                v-for="door in visibleDoors"
                :key="door.id"
                type="button"
                class="list-item"
                :class="{ active: door.id === selectedDoorId }"
                @click="selectDoor(door.id, true)"
              >
                <span class="role-dot" :class="roleOf(door)"></span>
                <div class="item-main">
                  <b>{{ door.id }} · {{ ROLE_LABEL[roleOf(door)] }}</b>
                  <small>{{ door.width.toFixed(2) }}m · {{ door.stairId ? `楼梯 ${door.stairId}` : door.elevatorId ? `电梯 ${door.elevatorId}` : door.connectedRoomIds?.length ? `房间 ${door.connectedRoomIds.join(',')}` : motionLabel(door.doorMotion) }}</small>
                </div>
                <span class="item-status" :class="door.status">{{ door.status === 'auto' ? '待审' : door.status === 'confirmed' ? '✓' : '改' }}</span>
              </button>
            </div>
            <button
              v-if="filteredDoors.length > DOOR_PREVIEW_COUNT"
              type="button"
              class="list-more-btn"
              :aria-expanded="doorsExpanded"
              @click="doorsExpanded = !doorsExpanded"
            >
              {{ doorsExpanded ? '收起清单' : `展开全部（共 ${filteredDoors.length} 项）` }}
              <ChevronDown :size="14" :class="{ open: doorsExpanded }" />
            </button>
            <div class="list-foot-action">
              <button type="button" class="batch-confirm-btn" @click="confirmAllAuto">
                <CheckCircle2 :size="14" />全部标记为已确认
              </button>
            </div>
          </div>

          <div v-else-if="activeTab === 'rooms'" class="tab-body">
            <div class="scroll-list">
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
              <label><span>墙体</span><input v-model="layers.showWalls" type="checkbox" /><i></i></label>
              <label><span>门（含楼梯出口/房间门）</span><input v-model="layers.showDoors" type="checkbox" /><i></i></label>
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
              <span><i style="background:#92400e" />电梯门</span>
              <span><i style="background:#7dd3fc" />窗</span>
              <span><i style="background:#2c526b" />外墙</span>
            </div>
            <div v-if="planWarnings.length" class="plan-warning-list">
              <div v-for="warning in planWarnings" :key="warning"><AlertTriangle :size="14" /><span>{{ warning }}</span></div>
            </div>
          </div>
        </section>

        <!-- 底部导出与跳转 -->
        <section class="panel sidebar-cta">
          <div class="save-hint" role="status" aria-live="polite">
            <CheckCircle2 :size="14" />
            <span>{{ saveNotice || (cloudBuildingId ? '所有审核修改实时保存本地并同步数据库' : '所有审核修改实时保存到本地仓库') }}</span>
          </div>
          <div class="cta-row">
            <button type="button" class="secondary-cta" @click="exportAuditJson"><FileJson :size="15" />导出记录</button>
            <RouterLink to="/building" class="primary-button">进入 3D 模型 <ArrowRight :size="16" /></RouterLink>
          </div>
        </section>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.plan-workbench-layout { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(0, 1fr) clamp(340px, 24vw, 420px); gap: 12px; align-items: stretch; }
.plan-stage { flex: 1; min-height: 360px; border-top: 1px solid var(--color-border); background: #fff; }
.plan-statusbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 14px; border-top: 1px solid var(--color-border); color: #475569; font-size: 11px; background: #f8fafc; }
.plan-statusbar > span { display: inline-flex; align-items: center; gap: 6px; }
.statusbar-metrics { display: inline-flex; flex-wrap: wrap; gap: 12px; font-family: var(--font-mono); color: #334155; }
.viewer-tools .audit-export-btn { width: auto; padding: 0 11px; gap: 5px; color: #1d4ed8; border-color: #bfdbfe; background: #eff6ff; font-size: 12px; font-weight: 600; }
.viewer-tools .audit-export-btn:hover { background: #dbeafe; border-color: #93c5fd; }

.plan-sidebar { display: flex; flex-direction: column; gap: 10px; min-height: 0; height: 100%; overflow: hidden; }
.audit-summary { padding: 11px 13px; flex-shrink: 0; }
.audit-head { display: flex; align-items: center; justify-content: space-between; color: #1e293b; font-size: 12px; }
.audit-head > div { display: flex; align-items: center; gap: 7px; color: #2563eb; }
.audit-head b { color: #0f172a; }
.audit-ratio { font: 600 12px var(--font-mono); color: #1d4ed8; }
.audit-progress-track { height: 6px; margin: 8px 0 9px; border-radius: 3px; background: #e2e8f0; overflow: hidden; }
.audit-progress-track i { display: block; height: 100%; background: linear-gradient(90deg, #2563eb, #10b981); transition: width .2s ease; }
.audit-pills { display: grid; grid-template-columns: repeat(2, 1fr); gap: 6px; }
.audit-pills span { display: flex; align-items: center; justify-content: space-between; padding: 5px 8px; border-radius: 5px; font-size: 11px; font-weight: 500; }
.audit-pills b { font-family: var(--font-mono); font-size: 12px; }
.pill-stair { background: #ecfdf5; color: #065f46; border: 1px solid #a7f3d0; }
.pill-room { background: #fffbeb; color: #92400e; border: 1px solid #fde68a; }
.pill-exit { background: #f0fdf4; color: #166534; border: 1px solid #bbf7d0; }
.pill-elev { background: #f8fafc; color: #475569; border: 1px solid #e2e8f0; }

.review-inspector { padding: 12px 13px; flex-shrink: 0; }
.inspector-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.inspector-head > div { display: flex; align-items: baseline; gap: 7px; }
.inspector-id { padding: 2px 7px; border-radius: 4px; background: #eff6ff; color: #1d4ed8; font: 700 12px var(--font-mono); }
.inspector-head b { color: #1e293b; font-size: 12px; }
.status-pill { padding: 2px 7px; border-radius: 4px; font-size: 11px; font-weight: 600; }
.status-pill.auto { background: #fef3c7; color: #92400e; }
.status-pill.confirmed { background: #dcfce7; color: #065f46; }
.status-pill.modified { background: #dbeafe; color: #1d4ed8; }
.inspector-context { margin: 6px 0 9px; color: #475569; font-size: 11px; line-height: 1.45; }
.role-label { margin-bottom: 6px; color: #334155; font-size: 11px; font-weight: 600; }
.role-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 5px; margin-bottom: 9px; }
.role-btn { min-height: 30px; padding: 0 6px; border: 1px solid var(--color-border); border-radius: 5px; background: #fff; color: #475569; font-size: 11px; font-weight: 500; transition: .14s ease; }
.role-btn:hover { border-color: #93c5fd; color: #1d4ed8; background: #f8fbff; }
.role-btn.active { border-color: #2563eb; background: #eff6ff; color: #1d4ed8; font-weight: 600; }

.exit-switch { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 8px; padding: 6px 8px; border: 1px solid #e2e8f0; border-radius: 5px; background: #f8fafc; color: #334155; font-size: 11px; cursor: pointer; }
.exit-switch input { display: none; }
.exit-switch i { position: relative; width: 30px; height: 17px; border-radius: 10px; background: #cbd5e1; transition: .16s; flex-shrink: 0; }
.exit-switch i::after { content: ""; position: absolute; top: 3px; left: 3px; width: 11px; height: 11px; border-radius: 50%; background: #fff; transition: .16s; }
.exit-switch input:checked + i { background: #10b981; }
.exit-switch input:checked + i::after { left: 16px; }

.note-field { display: flex; flex-direction: column; gap: 4px; margin-bottom: 9px; }
.note-field span { color: #475569; font-size: 11px; }
.note-field input { height: 32px; padding: 0 9px; border: 1px solid var(--color-border-strong); border-radius: 5px; color: #0f172a; font-size: 12px; background: #fff; }
.note-field input:focus { border-color: #2563eb; outline: 2px solid rgba(37, 99, 235, .2); outline-offset: 1px; }

.inspector-actions { display: flex; gap: 7px; }
.confirm-btn { flex: 1; min-height: 36px; font-size: 12px; }
.ghost-btn { min-height: 36px; display: inline-flex; align-items: center; gap: 4px; padding: 0 11px; border: 1px solid var(--color-border); border-radius: 6px; background: #fff; color: #475569; font-size: 12px; }
.ghost-btn:hover { background: #f8fafc; border-color: #cbd5e1; color: #0f172a; }
.room-doors-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; color: #475569; font-size: 11px; }
.mini-door-chip { padding: 3px 8px; border: 1px solid #bfdbfe; border-radius: 4px; background: #eff6ff; color: #1d4ed8; font: 600 11px var(--font-mono); }
.inspector-empty { min-height: 84px; display: flex; align-items: center; gap: 10px; color: #64748b; font-size: 12px; line-height: 1.5; }
.inspector-empty svg { color: #2563eb; }

.list-panel { flex: 1; min-height: 150px; display: flex; flex-direction: column; overflow: hidden; }
.tab-bar { display: grid; grid-template-columns: repeat(3, 1fr); border-bottom: 1px solid var(--color-border); background: #f8fafc; flex-shrink: 0; }
.tab-bar button { min-height: 38px; display: inline-flex; align-items: center; justify-content: center; gap: 4px; border: 0; border-bottom: 2px solid transparent; background: transparent; color: #64748b; font-size: 11px; font-weight: 600; }
.tab-bar button.active { color: #1d4ed8; border-bottom-color: #2563eb; background: #fff; }
.tab-body { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.filter-bar { display: flex; gap: 5px; padding: 8px 10px 4px; flex-shrink: 0; flex-wrap: wrap; }
.filter-bar button { min-height: 26px; padding: 0 8px; border: 1px solid var(--color-border); border-radius: 4px; background: #fff; color: #64748b; font-size: 11px; }
.filter-bar button.active { border-color: #93c5fd; background: #eff6ff; color: #1d4ed8; font-weight: 600; }
.scroll-list { flex: 1; min-height: 0; overflow-y: auto; padding: 6px 10px; display: flex; flex-direction: column; gap: 5px; }
.list-item { width: 100%; display: flex; align-items: center; gap: 9px; padding: 7px 9px; border: 1px solid #edf2f7; border-radius: 6px; background: #fff; text-align: left; transition: .12s ease; }
.list-item:hover { background: #f8fbff; border-color: #cbd5e1; }
.list-item.active { background: #eff6ff; border-color: #93c5fd; }
.role-dot { width: 9px; height: 9px; border-radius: 2px; flex-shrink: 0; background: #f59e0b; }
.role-dot.stair_exit { background: #059669; }
.role-dot.building_exit { background: #22c55e; }
.role-dot.elevator_door { background: #92400e; }
.role-dot.passage { background: #94a3b8; }
.role-dot.room { background: #2563eb; }
.item-main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.item-main b { color: #1e293b; font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.item-main small { color: #64748b; font-size: 11px; }
.item-status { padding: 2px 6px; border-radius: 4px; font-size: 10px; font-weight: 600; }
.item-status.auto { background: #fef3c7; color: #92400e; }
.item-status.confirmed { background: #dcfce7; color: #065f46; }
.item-status.modified { background: #dbeafe; color: #1d4ed8; }
.list-foot-action { padding: 6px 10px 8px; border-top: 1px solid #edf1f5; flex-shrink: 0; }
.list-more-btn { flex-shrink: 0; min-height: 30px; margin: 4px 10px 0; display: inline-flex; align-items: center; justify-content: center; gap: 5px; border: 1px dashed #c9d8e8; border-radius: 6px; background: #f8fafc; color: #2563eb; font-size: 12px; font-weight: 600; transition: background .15s ease, border-color .15s ease; }
.list-more-btn:hover { background: #eff6ff; border-color: #93c5fd; }
.list-more-btn:focus-visible { outline: 2px solid #2563eb; outline-offset: 1px; }
.list-more-btn svg { transition: transform .2s ease; }
.list-more-btn svg.open { transform: rotate(180deg); }
.batch-confirm-btn { width: 100%; min-height: 32px; display: inline-flex; align-items: center; justify-content: center; gap: 5px; border: 1px solid #bbf7d0; border-radius: 5px; background: #f0fdf4; color: #065f46; font-size: 11px; font-weight: 600; }
.batch-confirm-btn:hover { background: #dcfce7; }

.layers-body { overflow-y: auto; padding-bottom: 10px; }
.layers-body .display-setting label { cursor: pointer; min-height: 36px; }
.legend-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; padding: 8px 14px; border-top: 1px solid #edf1f5; font-size: 11px; color: #475569; }
.legend-grid span { display: inline-flex; align-items: center; gap: 5px; }
.legend-grid i { width: 11px; height: 7px; border-radius: 2px; display: inline-block; }
.plan-warning-list { display: flex; flex-direction: column; gap: 6px; padding: 8px 14px; border-top: 1px solid #edf1f5; }
.plan-warning-list > div { display: flex; align-items: flex-start; gap: 6px; color: #b45309; font-size: 11px; line-height: 1.45; }
.plan-warning-list svg { flex-shrink: 0; margin-top: 2px; }

.sidebar-cta { padding: 10px 12px; flex-shrink: 0; }
.save-hint { display: flex; align-items: center; gap: 6px; margin-bottom: 8px; color: #047857; font-size: 11px; }
.cta-row { display: grid; grid-template-columns: auto 1fr; gap: 8px; }
.secondary-cta { min-height: 38px; display: inline-flex; align-items: center; gap: 5px; padding: 0 12px; border: 1px solid #bfdbfe; border-radius: 6px; background: #eff6ff; color: #1d4ed8; font-size: 12px; font-weight: 600; }
.secondary-cta:hover { background: #dbeafe; }
.cta-row .primary-button { min-height: 38px; }

.plan-empty { min-height: 320px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px; color: #64748b; text-align: center; }
.plan-empty b { color: #334155; font-size: 14px; }
.plan-empty p { margin: 0; max-width: 440px; font-size: 12px; line-height: 1.7; }
.plan-empty svg { color: #2563eb; }

@media (max-width: 1024px) {
  .plan-workbench-layout { grid-template-columns: 1fr; }
  .plan-stage { height: 440px; }
  .plan-sidebar { height: auto; overflow: visible; }
  .list-panel { max-height: 380px; }
}
</style>

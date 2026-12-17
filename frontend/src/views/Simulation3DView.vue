<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import {
  ArrowRight,
  Ban,
  Box,
  CheckCircle2,
  CloudFog,
  Compass,
  Crosshair,
  Cuboid,
  DoorClosed,
  DoorOpen,
  Eye,
  Flame,
  GitCompareArrows,
  Layers,
  Lock,
  MousePointerClick,
  Navigation,
  Pause,
  Play,
  RefreshCw,
  Rotate3D,
  RotateCcw,
  Sofa,
  UserPlus,
  Users,
  Wind,
} from 'lucide-vue-next'
import SectionTitle from '../components/SectionTitle.vue'
import StepNav from '../components/StepNav.vue'
import Simulation3DCanvas, { type Furniture3DMode, type Sim3DToolMode } from '../components/Simulation3DCanvas.vue'
import { saveBuildingPlan } from '../services/building-api'
import {
  generateSimulationOccupants,
  runSimulation2D,
  type SimOccupantItem,
  type SimRoomBreakdown,
  type SimulationRunResponse,
} from '../services/simulation-api'
import { advancePlayback, flowAt } from '../services/simulation-playback'
import { cloudBuildingId, importedBuildingModel, importedFileName, persistImportedDrawing } from '../stores/cad-import'
import { recordSimulationResult } from '../stores/simulation-result'
import { isSemanticModelV2, type PlanCombustibleZone, type PlanPoint, type PlanWindowElement } from '../types/building-model'
import { getCombustiblePreset } from '../utils/combustible-tags'
import { evaluateWindowEscape } from '../utils/window-eligibility'

type WorkbenchMode = 'drill' | 'inspect'
type RunState = 'ready' | 'computing' | 'running' | 'paused' | 'done'
type DrillTab = 'events' | 'analysis' | 'exits' | 'rooms'
type InspectTab = 'windows' | 'furniture' | 'doors'

interface BaselineSnapshot {
  label: string
  durationSeconds: number
  evacuationRate: number
  trappedTotal: number
  maxFedPct: number
  score: number
}

const canvas3DRef = ref<InstanceType<typeof Simulation3DCanvas>>()
const workbenchMode = ref<WorkbenchMode>('drill')
const toolMode = ref<Sim3DToolMode>('fire')

// 3D viewport appearance controls
const cutawayWalls = ref(true)
const wallOpacity = ref(0.84)
const highlightWindows = ref(true)
const showGrid = ref(true)
const showSmoke = ref(true)
const showFlow = ref(false)
const followSelectedAgent = ref(false)
const furnitureMode = ref<Furniture3DMode>('clustered')
const furnitureStats = ref({ clusteredCount: 0, rawCount: 0, combustibleCount: 0 })

// Selection & inspector tabs
const drillTab = ref<DrillTab>('events')
const inspectTab = ref<InspectTab>('windows')
const selectedWindowId = ref<string | null>(null)
const selectedZoneId = ref<string | null>(null)
const selectedDoorId = ref<string | null>(null)
const selectedAgentId = ref<string | null>(null)
const hoverPoint = ref<PlanPoint | null>(null)
const saveNotice = ref('')

// Drill simulation scenario setup
const simState = ref<RunState>('ready')
const simError = ref('')
const intensity = ref<'较小' | '中等' | '猛烈'>('中等')
const totalAutoPeople = ref(24)
const slowRatioPercent = ref(18)
const seed = ref(42)
const manualProfile = ref<'adult' | 'slow'>('adult')
const speed = ref(1)

const fireOrigin = ref<PlanPoint | null>(null)
const autoOccupants = ref<SimOccupantItem[]>([])
const manualOccupants = ref<SimOccupantItem[]>([])
const simCombustibles = ref<PlanCombustibleZone[]>([])
const roomBreakdown = ref<SimRoomBreakdown[]>([])
const blockedDoorIds = ref<string[]>([])
const escapableWindowIds = ref<string[]>([])

const simResult = ref<SimulationRunResponse | null>(null)
const baselineSnapshot = ref<BaselineSnapshot | null>(null)
const playheadFloat = ref(0)
let playRaf = 0
let lastRafTs = 0
let manualSeq = 1
let noticeTimer = 0
let debounceTimer = 0

const model = computed(() => importedBuildingModel.value)
const semantic = computed(() => {
  const s = model.value?.semantic
  return s && isSemanticModelV2(s) ? s : null
})
const plan = computed(() => semantic.value?.plan ?? null)
const hasModel = computed(() => Boolean(semantic.value && plan.value))
const modelTitle = computed(() => (importedFileName.value || model.value?.source.fileName || '未命名建筑').replace(/\.[^.]+$/, ''))

const windows = computed(() => plan.value?.windows ?? [])
const combustibles = computed(() => plan.value?.combustibles ?? [])
const doors = computed(() => plan.value?.doors ?? [])
const floorLevel = computed(() => plan.value?.floorLevel ?? 1)

watch(
  () => combustibles.value.length,
  (len) => {
    if (len > 0 && furnitureMode.value === 'clustered') {
      furnitureMode.value = 'combustibles'
    }
  },
  { immediate: true },
)

const combinedOccupants = computed<SimOccupantItem[]>(() => [...autoOccupants.value, ...manualOccupants.value])
const totalPeopleCount = computed(() => combinedOccupants.value.length)

const frames = computed(() => simResult.value?.frames ?? [])
const frameIndex = computed(() => {
  if (!frames.value.length) return 0
  return Math.max(0, Math.min(frames.value.length - 1, Math.floor(playheadFloat.value)))
})
const currentFlow = computed(() => flowAt(frames.value, frameIndex.value, simResult.value?.flowVectors ?? []))
const interpAlpha = computed(() => Math.max(0, Math.min(1, playheadFloat.value - frameIndex.value)))
const currentFrame = computed(() => (frames.value.length ? frames.value[frameIndex.value] ?? null : null))
const nextFrame = computed(() => (frames.value.length ? frames.value[Math.min(frames.value.length - 1, frameIndex.value + 1)] ?? null : null))

const currentTimeSec = computed(() => currentFrame.value?.t ?? 0)
const totalDurationSec = computed(() => (frames.value.length ? frames.value[frames.value.length - 1]?.t ?? 0 : 0))
const formatClock = (secInput: number) => {
  const sec = Math.max(0, Math.round(secInput))
  return `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(sec % 60).padStart(2, '0')}`
}
const timeText = computed(() => formatClock(currentTimeSec.value))
const totalTimeText = computed(() => formatClock(totalDurationSec.value))

const evacuatedNow = computed(() => currentFrame.value?.evacuatedCount ?? 0)
const exposedNow = computed(() => currentFrame.value?.exposedCount ?? 0)
const trappedNow = computed(() => currentFrame.value?.trappedCount ?? 0)
const hrrNowKw = computed(() => currentFrame.value?.hrrKw ?? 0)
const fireAreaNow = computed(() => currentFrame.value?.fireAreaM2 ?? 0)

const activeFireRoomLabel = computed(() => {
  if (!fireOrigin.value || !plan.value) return '未设置（点击三维地板放置）'
  const pt = fireOrigin.value
  for (const room of plan.value.rooms) {
    if (room.polygon.length < 3) continue
    let inside = false
    for (let i = 0, j = room.polygon.length - 1; i < room.polygon.length; j = i++) {
      const xi = room.polygon[i].x; const zi = room.polygon[i].z
      const xj = room.polygon[j].x; const zj = room.polygon[j].z
      if (((zi > pt.z) !== (zj > pt.z)) && (pt.x < ((xj - xi) * (pt.z - zi)) / (zj - zi + 1e-12) + xi)) {
        inside = !inside
      }
    }
    if (inside) return `${room.label} #${room.id ?? ''}`.trim()
  }
  return '走廊 / 通道区域'
})

const visibleEvents = computed(() => {
  const all = simResult.value?.events ?? []
  if (!currentFrame.value && simState.value === 'ready') return []
  const now = simState.value === 'done' ? Number.MAX_SAFE_INTEGER : currentTimeSec.value + 0.1
  return all.filter((item) => item.t <= now)
})

const smokeAreaNow = computed(() => currentFrame.value?.smokeAreaM2 ?? 0)
const hrrPolyline = computed(() => {
  if (!frames.value.length) return ''
  const maxHrr = Math.max(500, simResult.value?.peakHrrKw ?? 1000)
  return frames.value
    .map((f, idx) => {
      const x = (idx / Math.max(1, frames.value.length - 1)) * 240
      const y = 58 - (f.hrrKw / maxHrr) * 50
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')
})
const hrrCursorX = computed(() => {
  if (frames.value.length <= 1) return 0
  return (playheadFloat.value / (frames.value.length - 1)) * 240
})

function saveCurrentAsBaseline() {
  if (!simResult.value) return
  baselineSnapshot.value = {
    label: `${intensity.value} · ${simResult.value.totalPeople}人`,
    durationSeconds: simResult.value.durationSeconds,
    evacuationRate: simResult.value.evacuationRate,
    trappedTotal: simResult.value.trappedTotal,
    maxFedPct: simResult.value.maxFedPct ?? 0,
    score: simResult.value.score,
  }
}

const selectedAgentInfo = computed(() => {
  if (!selectedAgentId.value) return null
  if (currentFrame.value) {
    const found = currentFrame.value.agents.find(([id]) => id === selectedAgentId.value)
    if (!found) return null
    const stateMap: Record<number, string> = {
      0: '反应等待',
      1: '正常疏散',
      2: '烟气暴露',
      3: '已撤离',
      4: '受困/失能',
      5: '正在破窗',
    }
    return {
      id: found[0],
      stateLabel: stateMap[found[3]] ?? '行进中',
      fedPct: found[4] ?? 0,
      breakPct: found[5] ?? 0,
    }
  }
  const setupOcc = combinedOccupants.value.find((o) => o.id === selectedAgentId.value)
  if (!setupOcc) return null
  return {
    id: setupOcc.id,
    stateLabel: setupOcc.profile === 'slow' ? '待演练（老幼慢速）' : '待演练（青壮年）',
    fedPct: 0,
    breakPct: 0,
  }
})

const windowEligibilityMap = computed(() => {
  const map = new Map<string, ReturnType<typeof evaluateWindowEscape>>()
  windows.value.forEach((win) => {
    map.set(win.id, evaluateWindowEscape(win, plan.value, floorLevel.value))
  })
  return map
})

const selectedWindow = computed(() => windows.value.find((w) => w.id === selectedWindowId.value) ?? null)
const selectedWindowMeta = computed(() => (selectedWindow.value ? windowEligibilityMap.value.get(selectedWindow.value.id) ?? null : null))
const selectedZone = computed(() => combustibles.value.find((z) => z.id === selectedZoneId.value) ?? null)
const selectedDoor = computed(() => doors.value.find((d) => d.id === selectedDoorId.value) ?? null)

function buildLocalFallbackOccupants(): SimOccupantItem[] {
  const p = plan.value
  if (!p) return []
  const list: SimOccupantItem[] = []
  const rooms = p.rooms
  if (!rooms.length) return []
  const totalArea = rooms.reduce((acc, r) => acc + Math.max(1, r.area ?? 4), 0)
  for (const room of rooms) {
    const quota = Math.max(1, Math.round((totalAutoPeople.value * Math.max(1, room.area ?? 4)) / totalArea))
    const cx = room.centroid?.x ?? room.polygon[0]?.x ?? 0
    const cz = room.centroid?.z ?? room.polygon[0]?.z ?? 0
    for (let i = 0; i < quota && list.length < totalAutoPeople.value; i++) {
      const angle = ((list.length * 137.5) % 360) * (Math.PI / 180)
      const rad = 0.25 + (i % 3) * 0.28
      list.push({
        id: `P${list.length + 1}`,
        x: Number((cx + Math.cos(angle) * rad).toFixed(2)),
        z: Number((cz + Math.sin(angle) * rad).toFixed(2)),
        profile: list.length % 5 === 0 ? 'slow' : 'adult',
        source: 'auto',
        room_id: room.id ?? null,
      })
    }
  }
  return list
}

async function refreshAutoOccupants() {
  if (!plan.value) return
  try {
    const res = await generateSimulationOccupants({
      building_id: cloudBuildingId.value,
      plan: plan.value,
      furniture: semantic.value?.furniture ?? [],
      combustibles: simCombustibles.value,
      total_people: totalAutoPeople.value,
      seed: seed.value,
      slow_ratio: slowRatioPercent.value / 100,
      fire_x: fireOrigin.value?.x ?? null,
      fire_z: fireOrigin.value?.z ?? null,
    })
    autoOccupants.value = res.occupants
    roomBreakdown.value = res.room_breakdown
  } catch {
    autoOccupants.value = buildLocalFallbackOccupants()
  }
}

function stopPlayback() {
  if (playRaf) window.cancelAnimationFrame(playRaf)
  playRaf = 0
  lastRafTs = 0
}

function resetToSetup() {
  stopPlayback()
  simState.value = 'ready'
  playheadFloat.value = 0
  simResult.value = null
}

function initializeFromPlan() {
  const p = plan.value
  if (!p) return
  stopPlayback()
  simResult.value = null
  playheadFloat.value = 0
  selectedAgentId.value = null
  simState.value = 'ready'
  simError.value = ''
  blockedDoorIds.value = []
  simCombustibles.value = [...(p.combustibles ?? [])]
  escapableWindowIds.value = p.windows
    .filter((w) => w.usableForEscape && evaluateWindowEscape(w, p, p.floorLevel ?? 1).eligible)
    .map((w) => w.id)

  const area = p.rooms.reduce((sum, r) => sum + Math.max(0, r.area ?? 0), 0)
  totalAutoPeople.value = area > 0 ? Math.max(10, Math.min(80, Math.round(area / 4.2))) : 20

  const targetRoom = p.rooms.find((r) => !r.label.includes('楼梯') && r.centroid) ?? p.rooms[0]
  if (targetRoom?.centroid) {
    fireOrigin.value = { x: targetRoom.centroid.x, z: targetRoom.centroid.z }
  } else {
    fireOrigin.value = { x: (p.bounds.minX + p.bounds.maxX) / 2, z: (p.bounds.minZ + p.bounds.maxZ) / 2 }
  }
  manualOccupants.value = []
  void refreshAutoOccupants()
}

watch(plan, () => {
  if (hasModel.value) initializeFromPlan()
}, { immediate: true })

watch([totalAutoPeople, slowRatioPercent, seed], () => {
  if (!hasModel.value) return
  window.clearTimeout(debounceTimer)
  debounceTimer = window.setTimeout(() => {
    resetToSetup()
    void refreshAutoOccupants()
  }, 180)
})

function startPlaybackLoop() {
  stopPlayback()
  simState.value = 'running'
  lastRafTs = 0
  const tick = (now: number) => {
    if (!frames.value.length) return
    if (!lastRafTs) lastRafTs = now
    const dtSec = Math.min(0.1, (now - lastRafTs) / 1000)
    lastRafTs = now
    playheadFloat.value = advancePlayback(frames.value, playheadFloat.value, dtSec * speed.value)
    const maxIdx = Math.max(0, frames.value.length - 1)
    if (playheadFloat.value >= maxIdx) {
      playheadFloat.value = maxIdx
      stopPlayback()
      simState.value = 'done'
      return
    }
    playRaf = window.requestAnimationFrame(tick)
  }
  playRaf = window.requestAnimationFrame(tick)
}

watch(speed, () => {
  if (simState.value === 'running') startPlaybackLoop()
})

async function startOrResumeSimulation() {
  if (!plan.value) return
  if (simState.value === 'paused' && simResult.value) {
    startPlaybackLoop()
    return
  }
  if (simState.value === 'done' && simResult.value) {
    playheadFloat.value = 0
    startPlaybackLoop()
    return
  }
  if (!fireOrigin.value) {
    simError.value = '请先在三维场景地板点击设置一个起火点'
    return
  }
  if (!combinedOccupants.value.length) {
    simError.value = '当前人员数量为 0，请调整人数滑块或点放人员'
    return
  }

  simError.value = ''
  simState.value = 'computing'
  try {
    const res = await runSimulation2D({
      building_id: cloudBuildingId.value,
      plan: plan.value,
      furniture: semantic.value?.furniture ?? [],
      combustibles: simCombustibles.value,
      fire_x: fireOrigin.value.x,
      fire_z: fireOrigin.value.z,
      intensity: intensity.value,
      total_people: totalAutoPeople.value,
      seed: seed.value,
      slow_ratio: slowRatioPercent.value / 100,
      occupants_override: combinedOccupants.value,
      blocked_door_ids: blockedDoorIds.value,
      escapable_window_ids: escapableWindowIds.value,
      max_seconds: 150,
    })
    simResult.value = res
    recordSimulationResult(res, modelTitle.value, '3d')
    playheadFloat.value = 0
    toolMode.value = 'inspect'
    startPlaybackLoop()
  } catch (err) {
    simState.value = 'ready'
    simError.value = err instanceof Error ? err.message : '后端推演服务连接失败，请确认后台服务已启动'
  }
}

function pauseSimulation() {
  stopPlayback()
  simState.value = 'paused'
}

function onScrub(event: Event) {
  if (!frames.value.length) return
  stopPlayback()
  simState.value = 'paused'
  playheadFloat.value = Number((event.target as HTMLInputElement).value)
}

function onSetFire(pt: PlanPoint) {
  resetToSetup()
  fireOrigin.value = pt
  void refreshAutoOccupants()
}

function onAddPerson(pt: PlanPoint) {
  resetToSetup()
  manualOccupants.value = [
    ...manualOccupants.value,
    {
      id: `M${manualSeq++}`,
      x: Number(pt.x.toFixed(2)),
      z: Number(pt.z.toFixed(2)),
      profile: manualProfile.value,
      source: 'manual',
    },
  ]
}

function onToggleDoor(doorId: string) {
  resetToSetup()
  selectedDoorId.value = doorId
  selectedAgentId.value = null
  selectedWindowId.value = null
  if (blockedDoorIds.value.includes(doorId)) {
    blockedDoorIds.value = blockedDoorIds.value.filter((id) => id !== doorId)
  } else {
    blockedDoorIds.value = [...blockedDoorIds.value, doorId]
  }
}

function onToggleWindowDrill(windowId: string) {
  resetToSetup()
  simError.value = ''
  selectedWindowId.value = windowId
  selectedAgentId.value = null
  selectedDoorId.value = null
  if (escapableWindowIds.value.includes(windowId)) {
    escapableWindowIds.value = escapableWindowIds.value.filter((id) => id !== windowId)
    return
  }
  const win = windows.value.find((w) => w.id === windowId)
  if (!win) return
  const check = evaluateWindowEscape(win, plan.value, floorLevel.value)
  if (!check.eligible) {
    simError.value = `${windowId} 不可设为破窗逃生：${check.reason}`
    return
  }
  escapableWindowIds.value = [...escapableWindowIds.value, windowId]
}

function selectWindow(windowId: string | null, focusCamera = true) {
  selectedWindowId.value = windowId
  if (windowId) {
    selectedZoneId.value = null
    selectedDoorId.value = null
    selectedAgentId.value = null
    inspectTab.value = 'windows'
    if (focusCamera) {
      const target = windows.value.find((w) => w.id === windowId)
      if (target) canvas3DRef.value?.focusPoint3D(target.x, (target.sillHeight ?? 0.9) + (target.height ?? 1.5) / 2, target.z)
    }
  }
}

function selectZone(zoneId: string | null, focusCamera = true) {
  selectedZoneId.value = zoneId
  if (zoneId) {
    selectedWindowId.value = null
    selectedDoorId.value = null
    selectedAgentId.value = null
    inspectTab.value = 'furniture'
    if (focusCamera) {
      const target = combustibles.value.find((z) => z.id === zoneId)
      if (target) canvas3DRef.value?.focusPoint3D(target.x, 0.5, target.z)
    }
  }
}

function selectDoor(doorId: string | null, focusCamera = true) {
  selectedDoorId.value = doorId
  if (doorId) {
    selectedWindowId.value = null
    selectedZoneId.value = null
    selectedAgentId.value = null
    inspectTab.value = 'doors'
    if (focusCamera) {
      const target = doors.value.find((d) => d.id === doorId)
      if (target) canvas3DRef.value?.focusPoint3D(target.x, 1.0, target.z)
    }
  }
}

function selectAgent(agentId: string | null) {
  selectedAgentId.value = agentId
  if (agentId) {
    selectedWindowId.value = null
    selectedDoorId.value = null
    selectedZoneId.value = null
  }
}

const notifySaved = (text: string) => {
  saveNotice.value = text
  window.clearTimeout(noticeTimer)
  noticeTimer = window.setTimeout(() => { saveNotice.value = '' }, 2600)
}

async function toggleWindowEscape(win: PlanWindowElement) {
  if (!plan.value || !model.value || !semantic.value) return
  const check = windowEligibilityMap.value.get(win.id)
  if (!check?.eligible) return
  win.usableForEscape = !win.usableForEscape

  // Keep drill window state in sync
  if (win.usableForEscape && !escapableWindowIds.value.includes(win.id)) {
    escapableWindowIds.value = [...escapableWindowIds.value, win.id]
  } else if (!win.usableForEscape) {
    escapableWindowIds.value = escapableWindowIds.value.filter((id) => id !== win.id)
  }

  await persistImportedDrawing(model.value)
  if (cloudBuildingId.value) {
    try {
      await saveBuildingPlan(cloudBuildingId.value, plan.value)
      notifySaved(`已同步 ${win.id} 破窗设置到数据库`)
    } catch {
      notifySaved(`已本地更新 ${win.id} 破窗设置`)
    }
  } else {
    notifySaved(`已更新 ${win.id} 破窗设置`)
  }
}

function rerollPositions() {
  seed.value = Math.floor(Math.random() * 9000) + 100
}

onBeforeUnmount(() => {
  stopPlayback()
  window.clearTimeout(noticeTimer)
  window.clearTimeout(debounceTimer)
})
</script>

<template>
  <div class="page-content sim3d-view">
    <div class="page-heading">
      <div>
        <StepNav />
        <h2>三维火灾与疏散模拟演练</h2>
        <p>在真实米制三维建筑内设置起火点、投放大批疏散人员并封堵门窗，实时推演立体火焰蔓延、走廊浓烟扩散与多出口逃生过程。</p>
      </div>
    </div>

    <section v-if="!hasModel" class="panel sim3d-empty">
      <Cuboid :size="36" />
      <b>还没有可用的三维语义建筑模型</b>
      <p>请先前往「图纸解析」上传建筑图纸并完成识别，再进入三维场景开展火灾疏散模拟演练。</p>
      <RouterLink to="/blueprint" class="primary-button">去上传图纸 <ArrowRight :size="16" /></RouterLink>
    </section>

    <div v-else class="sim3d-workbench">
      <!-- 左侧三维主视口卡片 -->
      <section class="panel stage-panel">
        <SectionTitle :title="modelTitle" :subtitle="workbenchMode === 'drill' ? '三维火场蔓延 · 浓烟热层 · 门烧穿与人员逃生追踪' : '核验门窗洞口对齐、可破窗规范与家具聚簇效果'" tag="三维演练">
          <div class="viewer-tools">
            <div class="mode-switch" role="tablist" aria-label="工作模式切换">
              <button type="button" :class="{ active: workbenchMode === 'drill' }" @click="workbenchMode = 'drill'">
                <Flame :size="13" /><span>三维演练</span>
              </button>
              <button type="button" :class="{ active: workbenchMode === 'inspect' }" @click="workbenchMode = 'inspect'">
                <Sofa :size="13" /><span>模型核验</span>
              </button>
            </div>
            <button
              type="button"
              :class="{ active: cutawayWalls }"
              title="切换 1.45 米剖切透视"
              @click="cutawayWalls = !cutawayWalls"
            >
              <Layers :size="13" /><span>{{ cutawayWalls ? '剖切: 开' : '全高墙' }}</span>
            </button>
            <button
              v-if="workbenchMode === 'drill'"
              type="button"
              :class="{ active: showSmoke }"
              title="显示或隐藏三维热烟气扩散层"
              @click="showSmoke = !showSmoke"
            >
              <CloudFog :size="13" /><span>烟雾</span>
            </button>
            <button
              v-if="workbenchMode === 'drill'"
              type="button"
              :class="{ active: showFlow }"
              title="显示或隐藏三维逃生流线指示箭头"
              @click="showFlow = !showFlow"
            >
              <Navigation :size="13" /><span>流线</span>
            </button>
            <button type="button" title="高空俯视沙盘" @click="canvas3DRef?.setTopView()">
              <Compass :size="13" /><span>俯视</span>
            </button>
            <button type="button" title="重置三维斜视角" @click="canvas3DRef?.resetView()">
              <Rotate3D :size="13" />
            </button>
            <button type="button" :class="{ active: showGrid }" title="显示或隐藏米制网格" @click="showGrid = !showGrid">
              <Eye :size="13" />
            </button>
          </div>
        </SectionTitle>

        <!-- 第二行控制条：演练交互工具 OR 模型核验家具切换 -->
        <div v-if="workbenchMode === 'drill'" class="mode-strip" role="toolbar" aria-label="三维演练交互工具">
          <span class="strip-label"><MousePointerClick :size="13" />交互工具：</span>
          <button type="button" :class="{ active: toolMode === 'inspect' }" @click="toolMode = 'inspect'">
            <Rotate3D :size="12" /><span>漫游/点人</span>
          </button>
          <button type="button" class="fire-btn" :class="{ active: toolMode === 'fire' }" @click="toolMode = 'fire'">
            <Flame :size="12" /><span>点放起火点</span>
          </button>
          <button type="button" :class="{ active: toolMode === 'add-person' }" @click="toolMode = 'add-person'">
            <UserPlus :size="12" /><span>点放人员</span>
          </button>
          <button type="button" :class="{ active: toolMode === 'block-door' }" @click="toolMode = 'block-door'">
            <DoorClosed :size="12" /><span>封堵/解封门</span>
          </button>
          <button type="button" :class="{ active: toolMode === 'toggle-window' }" @click="toolMode = 'toggle-window'">
            <Wind :size="12" /><span>切换破窗</span>
          </button>

          <label class="opacity-control">
            <span>墙透明</span>
            <input v-model.number="wallOpacity" type="range" min="0.25" max="1" step="0.05" aria-label="墙体透明度" />
            <b>{{ Math.round(wallOpacity * 100) }}%</b>
          </label>
        </div>

        <div v-else class="mode-strip" role="toolbar" aria-label="三维家具建模方式切换">
          <span class="strip-label"><Sofa :size="13" />家具渲染：</span>
          <button type="button" :class="{ active: furnitureMode === 'combustibles' }" @click="furnitureMode = 'combustibles'">
            手绘标定 ({{ furnitureStats.combustibleCount }})
          </button>
          <button type="button" :class="{ active: furnitureMode === 'clustered' }" @click="furnitureMode = 'clustered'">
            智能聚簇 ({{ furnitureStats.clusteredCount }})
          </button>
          <button type="button" class="warn-btn" :class="{ active: furnitureMode === 'raw' }" @click="furnitureMode = 'raw'">
            原始碎块对比 ({{ furnitureStats.rawCount }})
          </button>
          <button type="button" :class="{ active: furnitureMode === 'none' }" @click="furnitureMode = 'none'">
            隐藏家具
          </button>
          <button type="button" :class="{ active: highlightWindows }" @click="highlightWindows = !highlightWindows">
            窗户分色
          </button>

          <label class="opacity-control">
            <span>墙透明</span>
            <input v-model.number="wallOpacity" type="range" min="0.25" max="1" step="0.05" aria-label="墙体透明度" />
            <b>{{ Math.round(wallOpacity * 100) }}%</b>
          </label>
        </div>

        <div class="stage-wrap">
          <Simulation3DCanvas
            ref="canvas3DRef"
            :model="model"
            :workbench-mode="workbenchMode"
            :tool-mode="toolMode"
            :furniture-mode="furnitureMode"
            :cutaway-walls="cutawayWalls"
            :wall-opacity="wallOpacity"
            :highlight-windows="highlightWindows"
            :show-grid="showGrid"
            :show-smoke="showSmoke"
            :show-flow="showFlow"
            :follow-selected-agent="followSelectedAgent"
            :selected-window-id="selectedWindowId"
            :selected-zone-id="selectedZoneId"
            :selected-door-id="selectedDoorId"
            :selected-agent-id="selectedAgentId"
            :fire-origin="fireOrigin"
            :occupants="combinedOccupants"
            :blocked-door-ids="blockedDoorIds"
            :escapable-window-ids="escapableWindowIds"
            :frames="frames"
            :current-frame-index="frameIndex"
            :current-frame="currentFrame"
            :next-frame="nextFrame"
            :interp-alpha="interpAlpha"
            :flow-vectors="currentFlow"
            @select-window="selectWindow($event, workbenchMode === 'inspect')"
            @select-zone="selectZone($event, workbenchMode === 'inspect')"
            @select-door="selectDoor($event, workbenchMode === 'inspect')"
            @select-agent="selectAgent"
            @set-fire="onSetFire"
            @add-person="onAddPerson"
            @toggle-door="onToggleDoor"
            @toggle-window="onToggleWindowDrill"
            @hover-point="hoverPoint = $event"
            @stats-update="furnitureStats = $event"
          />

          <div v-if="hoverPoint && workbenchMode === 'drill' && (toolMode === 'fire' || toolMode === 'add-person')" class="coord-chip">
            坐标 {{ hoverPoint.x.toFixed(1) }}米, {{ hoverPoint.z.toFixed(1) }}米
          </div>

          <div class="legend-bar">
            <template v-if="workbenchMode === 'drill'">
              <span><i style="background:#2dd4bf" />正常疏散</span>
              <span><i style="background:#fbbf24" />烟气暴露</span>
              <span><i style="background:#fb923c" />破窗逃生</span>
              <span><i style="background:#ef4444" />受困失能</span>
              <span><i style="background:#f97316" />火焰/引燃</span>
              <span><i style="background:#10b981" />安全出口</span>
            </template>
            <template v-else>
              <span><i style="background:#fb923c" />已设破窗逃生</span>
              <span><i style="background:#38bdf8" />合标外窗（可破）</span>
              <span><i style="background:#94a3b8" />不合标窗户</span>
              <span><i style="background:#10b981" />逃生出口 / 楼梯</span>
              <span><i style="background:#ef4444" />电梯禁区</span>
              <span><i style="background:#ca8a04" />家具体块</span>
            </template>
          </div>
        </div>

        <!-- 三维回放时间轴与实时火情栏 -->
        <div v-if="workbenchMode === 'drill'" class="timeline-bar">
          <div class="tl-controls">
            <button
              type="button"
              class="tl-play-btn"
              :disabled="simState === 'computing'"
              @click="simState === 'running' ? pauseSimulation() : startOrResumeSimulation()"
            >
              <Pause v-if="simState === 'running'" :size="13" />
              <Play v-else :size="13" fill="currentColor" />
              <span>{{ simState === 'running' ? '暂停' : simState === 'paused' ? '继续' : simState === 'done' ? '重播' : '推演' }}</span>
            </button>
            <button type="button" class="tl-reset-btn" :disabled="!simResult" title="重置回放进度" @click="resetToSetup">
              <RotateCcw :size="13" />
            </button>
            <div class="speed-group" role="group" aria-label="回放倍速">
              <button
                v-for="sp in [0.5, 1, 2, 4]"
                :key="sp"
                type="button"
                :class="{ active: speed === sp }"
                @click="speed = sp"
              >
                {{ sp }}倍
              </button>
            </div>
          </div>

          <div class="tl-scrubber">
            <span class="tl-clock">{{ timeText }} / {{ totalTimeText }}</span>
            <input
              type="range"
              min="0"
              :max="Math.max(0, frames.length - 1)"
              step="0.1"
              :value="playheadFloat"
              :disabled="!frames.length"
              aria-label="演练时间轴"
              @input="onScrub"
            />
          </div>

          <div class="tl-metrics">
            <span class="m-chip ok">撤离 <b>{{ evacuatedNow }}</b>/{{ totalPeopleCount }}</span>
            <span class="m-chip warn">暴露 <b>{{ exposedNow }}</b></span>
            <span class="m-chip danger">受困 <b>{{ trappedNow }}</b></span>
            <span class="m-chip fire">热释放 <b>{{ Math.round(hrrNowKw) }}</b> 千瓦 · 火面 {{ fireAreaNow.toFixed(1) }}米²</span>
          </div>
        </div>
      </section>

      <!-- 右侧控制台（演练模式 / 核验模式共用容器，仅列表区局部滚动） -->
      <aside class="sim3d-sidebar">
        <template v-if="workbenchMode === 'drill'">
          <section class="panel config-card">
            <div class="card-head">
              <b>灾情与人员配置</b>
              <small>点击左侧三维场景直接放置</small>
            </div>

            <div class="fire-pill" :class="{ unset: !fireOrigin }">
              <Flame :size="14" />
              <div class="fire-pill-copy">
                <b>{{ activeFireRoomLabel }}</b>
                <small v-if="fireOrigin">三维坐标 ({{ fireOrigin.x.toFixed(1) }}米, {{ fireOrigin.z.toFixed(1) }}米)</small>
              </div>
              <button
                v-if="fireOrigin"
                type="button"
                class="mini-btn"
                title="镜头飞往起火点"
                @click="canvas3DRef?.focusFireOrigin()"
              >
                聚焦
              </button>
            </div>

            <div class="segmented" role="group" aria-label="火灾成长速率">
              <button
                v-for="item in (['较小', '中等', '猛烈'] as const)"
                :key="item"
                type="button"
                :class="{ active: intensity === item }"
                @click="intensity = item; resetToSetup()"
              >
                {{ item }}火势
              </button>
            </div>

            <div class="slider-row">
              <span>自动人数 <b>{{ totalAutoPeople }}人</b></span>
              <input v-model.number="totalAutoPeople" type="range" min="0" max="150" aria-label="自动生成人数" />
              <button type="button" class="mini-btn" @click="rerollPositions"><RefreshCw :size="11" />重随机</button>
            </div>

            <div class="slider-row">
              <span>慢速占比 <b>{{ slowRatioPercent }}%</b></span>
              <input v-model.number="slowRatioPercent" type="range" min="0" max="50" step="2" aria-label="慢速人员占比" />
            </div>

            <div class="manual-strip">
              <span>手添人员 ({{ manualOccupants.length }})</span>
              <div>
                <button type="button" :class="{ active: manualProfile === 'adult' }" @click="manualProfile = 'adult'">青壮年</button>
                <button type="button" :class="{ active: manualProfile === 'slow' }" @click="manualProfile = 'slow'">老幼</button>
                <button v-if="manualOccupants.length" type="button" class="clear-btn" @click="manualOccupants = []; resetToSetup()">清空</button>
              </div>
            </div>

            <div class="env-mini">
              <span><DoorClosed :size="12" />封门 <b>{{ blockedDoorIds.length }}</b></span>
              <span><Wind :size="12" />破窗 <b>{{ escapableWindowIds.length }}</b></span>
              <span><Ban :size="12" />电梯 <b>禁行</b></span>
            </div>

            <p v-if="simError" class="sim-error" role="alert">{{ simError }}</p>

            <button
              v-if="simState === 'ready' || simState === 'done'"
              type="button"
              class="primary-button full run-btn"
              @click="startOrResumeSimulation"
            >
              <Play :size="15" fill="currentColor" />
              {{ simState === 'done' ? '重新播放三维演练' : '启动三维疏散演练' }}
            </button>
            <button v-else-if="simState === 'computing'" type="button" class="primary-button full run-btn" disabled>
              正在计算火势蔓延与疏散势场...
            </button>
            <button v-else-if="simState === 'running'" type="button" class="danger-button full run-btn" @click="pauseSimulation">
              <Pause :size="15" />暂停三维演练
            </button>
            <button v-else type="button" class="primary-button full run-btn" @click="startOrResumeSimulation">
              <Play :size="15" fill="currentColor" />继续三维演练
            </button>
          </section>

          <!-- 选中三维人员或门窗追踪卡 -->
          <section v-if="selectedAgentInfo || selectedDoor || selectedWindow" class="panel inspector-card">
            <template v-if="selectedAgentInfo">
              <div class="insp-head">
                <div>
                  <span class="insp-badge door">{{ selectedAgentInfo.id }}</span>
                  <b>{{ selectedAgentInfo.stateLabel }}</b>
                </div>
                <button
                  type="button"
                  class="follow-btn"
                  :class="{ active: followSelectedAgent }"
                  @click="followSelectedAgent = !followSelectedAgent"
                >
                  <Crosshair :size="12" /><span>{{ followSelectedAgent ? '取消跟随' : '镜头跟随' }}</span>
                </button>
              </div>
              <p class="insp-desc">
                累计烟毒剂量 (FED)：<b>{{ selectedAgentInfo.fedPct }}%</b>
                <template v-if="selectedAgentInfo.breakPct > 0"> · 破窗进度：<b>{{ selectedAgentInfo.breakPct }}%</b></template>
              </p>
            </template>

            <template v-else-if="selectedDoor">
              <div class="insp-head">
                <div><span class="insp-badge door">{{ selectedDoor.id }}</span><b>宽 {{ selectedDoor.width.toFixed(2) }}米</b></div>
                <button type="button" class="follow-btn" :class="{ active: blockedDoorIds.includes(selectedDoor.id) }" @click="onToggleDoor(selectedDoor.id)">
                  {{ blockedDoorIds.includes(selectedDoor.id) ? '已封堵（点击解封）' : '点击封堵此门' }}
                </button>
              </div>
            </template>

            <template v-else-if="selectedWindow">
              <div class="insp-head">
                <div><span class="insp-badge win">{{ selectedWindow.id }}</span><b>宽 {{ selectedWindow.width.toFixed(2) }}米</b></div>
                <button
                  type="button"
                  class="follow-btn"
                  :class="{ active: escapableWindowIds.includes(selectedWindow.id) }"
                  @click="onToggleWindowDrill(selectedWindow.id)"
                >
                  {{ escapableWindowIds.includes(selectedWindow.id) ? '已允许破窗逃生' : '设为可破窗逃生' }}
                </button>
              </div>
            </template>
          </section>

          <!-- 演练事件/火势对比/出口/房间滚动区 -->
          <section class="panel list-card">
            <div class="tab-bar tab-bar-4" role="tablist">
              <button type="button" role="tab" :class="{ active: drillTab === 'events' }" @click="drillTab = 'events'">
                事件 ({{ visibleEvents.length }})
              </button>
              <button type="button" role="tab" :class="{ active: drillTab === 'analysis' }" @click="drillTab = 'analysis'">
                火势对比
              </button>
              <button type="button" role="tab" :class="{ active: drillTab === 'exits' }" @click="drillTab = 'exits'">
                出口 ({{ simResult?.exitBreakdown.length ?? 0 }})
              </button>
              <button type="button" role="tab" :class="{ active: drillTab === 'rooms' }" @click="drillTab = 'rooms'">
                房间 ({{ roomBreakdown.length }})
              </button>
            </div>

            <div v-if="drillTab === 'events'" class="scroll-list">
              <div v-if="!visibleEvents.length" class="empty-tip">
                点击「启动三维疏散演练」后，将在此按秒实时记录起火报警、家具引燃、门体烧穿、折返绕行与破窗逃生事件。
              </div>
              <div v-for="(ev, idx) in visibleEvents" :key="idx" class="ev-item" :class="ev.kind">
                <span class="ev-t">{{ ev.t.toFixed(1) }}秒</span>
                <div>
                  <b>{{ ev.title }}</b>
                  <small>{{ ev.detail }}</small>
                </div>
              </div>
            </div>

            <div v-else-if="drillTab === 'analysis'" class="scroll-list">
              <div class="analysis-block">
                <div class="ab-head">
                  <span><Flame :size="13" style="color:#f97316" />火势成长 (热释放曲线)</span>
                  <small>峰值 {{ simResult ? `${Math.round(simResult.peakHrrKw)} 千瓦` : '--' }}</small>
                </div>
                <div class="mini-kpi-row">
                  <div><small>当前功率</small><b>{{ Math.round(hrrNowKw) }}千瓦</b></div>
                  <div><small>明火覆盖</small><b>{{ fireAreaNow.toFixed(1) }}米²</b></div>
                  <div><small>浓烟扩散</small><b>{{ smokeAreaNow.toFixed(1) }}米²</b></div>
                </div>
                <svg class="hrr-spark" viewBox="0 0 240 62" preserveAspectRatio="none" aria-label="三维火灾热释放曲线">
                  <line x1="0" y1="58" x2="240" y2="58" stroke="#e2e8f0" stroke-width="1" />
                  <polyline v-if="hrrPolyline" fill="none" stroke="#f97316" stroke-width="2" :points="hrrPolyline" />
                  <line v-if="hrrPolyline" :x1="hrrCursorX" y1="4" :x2="hrrCursorX" y2="58" stroke="#2563eb" stroke-width="1.5" stroke-dasharray="3 2" />
                  <text v-else x="120" y="34" text-anchor="middle" fill="#94a3b8" font-size="10">启动三维演练后绘制实时火势曲线</text>
                </svg>
              </div>

              <div class="analysis-block">
                <div class="ab-head">
                  <span><GitCompareArrows :size="13" style="color:#2563eb" />方案对照基准</span>
                  <button type="button" class="mini-btn" :disabled="!simResult" @click="saveCurrentAsBaseline">
                    {{ baselineSnapshot ? '更新基准' : '保存基准' }}
                  </button>
                </div>
                <div v-if="simResult && baselineSnapshot" class="ab-deltas">
                  <div>
                    <small>疏散耗时</small>
                    <b>{{ simResult.durationSeconds.toFixed(1) }}秒</b>
                    <em :class="{ good: simResult.durationSeconds <= baselineSnapshot.durationSeconds }">
                      {{ (simResult.durationSeconds - baselineSnapshot.durationSeconds) >= 0 ? '+' : '' }}{{ (simResult.durationSeconds - baselineSnapshot.durationSeconds).toFixed(1) }}秒
                    </em>
                  </div>
                  <div>
                    <small>安全撤离率</small>
                    <b>{{ simResult.evacuationRate }}%</b>
                    <em :class="{ good: simResult.evacuationRate >= baselineSnapshot.evacuationRate }">
                      {{ (simResult.evacuationRate - baselineSnapshot.evacuationRate) >= 0 ? '+' : '' }}{{ (simResult.evacuationRate - baselineSnapshot.evacuationRate).toFixed(1) }}%
                    </em>
                  </div>
                  <div>
                    <small>峰值烟毒</small>
                    <b>{{ simResult.maxFedPct ?? 0 }}%</b>
                    <em :class="{ good: (simResult.maxFedPct ?? 0) <= baselineSnapshot.maxFedPct }">
                      {{ ((simResult.maxFedPct ?? 0) - baselineSnapshot.maxFedPct) >= 0 ? '+' : '' }}{{ (simResult.maxFedPct ?? 0) - baselineSnapshot.maxFedPct }}%
                    </em>
                  </div>
                </div>
                <p v-else class="ab-tip">演练结束后点击「保存基准」，再修改三维破窗/封门配置重新推演，即可对比效果差值。</p>
              </div>
            </div>

            <div v-else-if="drillTab === 'exits'" class="scroll-list">
              <div v-if="!simResult?.exitBreakdown.length" class="empty-tip">启动三维演练后展示各出口及可破窗撤离统计。</div>
              <div v-for="ex in simResult?.exitBreakdown ?? []" :key="ex.id" class="list-item">
                <span class="dot" :style="{ background: ex.burnedThrough ? '#ef4444' : ex.blocked ? '#f59e0b' : '#10b981' }" />
                <div class="item-copy">
                  <b>{{ ex.id }} · {{ ex.kind === 'breakable_window' ? '破窗逃生口' : '建筑出口' }}</b>
                  <small>{{ ex.burnedThrough ? '已被火焰烧穿' : ex.blocked ? '烟火或人工封堵' : '通行正常' }}</small>
                </div>
                <span class="pill blue">{{ ex.count }} 人</span>
              </div>
            </div>

            <div v-else class="scroll-list">
              <div v-if="!roomBreakdown.length" class="empty-tip">当前未识别出独立房间多边形，人员按全楼通道均匀分布。</div>
              <div v-for="rb in roomBreakdown" :key="rb.room_id" class="list-item">
                <Users :size="13" style="color:#2563eb;flex-shrink:0" />
                <div class="item-copy">
                  <b>{{ rb.label }}</b>
                  <small>面积 {{ rb.area.toFixed(1) }}米²</small>
                </div>
                <span class="pill blue">{{ rb.count }} 人</span>
              </div>
            </div>
          </section>
        </template>

        <!-- 模型核验模式右侧栏（完全保留建模核对能力） -->
        <template v-else>
          <section class="panel summary-card">
            <div class="summary-grid">
              <div><small>窗户总数</small><b>{{ windows.length }} 扇</b></div>
              <div><small>已设破窗</small><b>{{ windows.filter((w) => w.usableForEscape).length }} 扇</b></div>
              <div><small>手绘标定家具</small><b>{{ furnitureStats.combustibleCount }} 处</b></div>
              <div><small>智能聚簇后</small><b>{{ furnitureStats.clusteredCount }} <em class="dim">/{{ furnitureStats.rawCount }}</em></b></div>
            </div>
          </section>

          <section class="panel inspector-card">
            <template v-if="selectedWindow">
              <div class="insp-head">
                <div>
                  <span class="insp-badge win">{{ selectedWindow.id }}</span>
                  <b>宽 {{ selectedWindow.width.toFixed(2) }}米 · 窗台 {{ (selectedWindow.sillHeight ?? 0.9).toFixed(2) }}米</b>
                </div>
                <span class="status-tag" :class="!selectedWindowMeta?.eligible ? 'locked' : selectedWindow.usableForEscape ? 'escape' : 'ok'">
                  {{ !selectedWindowMeta?.eligible ? '不可破窗' : selectedWindow.usableForEscape ? '已设破窗' : '合标外窗' }}
                </span>
              </div>
              <p class="insp-desc">
                <template v-if="selectedWindowMeta?.eligible">三维窗框与外墙洞口对齐，满足低层破窗逃生规范，可直接在此切换逃生资格。</template>
                <template v-else><Lock :size="12" style="display:inline;vertical-align:-2px;margin-right:3px;" />{{ selectedWindowMeta?.reason }}</template>
              </p>
              <label class="switch-row" :class="{ locked: !selectedWindowMeta?.eligible }">
                <span>允许破窗逃生（三维标橙高亮）</span>
                <input
                  type="checkbox"
                  :checked="Boolean(selectedWindow.usableForEscape && selectedWindowMeta?.eligible)"
                  :disabled="!selectedWindowMeta?.eligible"
                  @change="toggleWindowEscape(selectedWindow)"
                />
                <i />
              </label>
            </template>
            <template v-else-if="selectedZone">
              <div class="insp-head">
                <div><span class="insp-badge zone">{{ selectedZone.id }}</span><b>{{ selectedZone.label }} · {{ selectedZone.width.toFixed(1) }}×{{ selectedZone.depth.toFixed(1) }}米</b></div>
                <span class="status-tag escape">火势 {{ selectedZone.fireBoost.toFixed(1) }}倍</span>
              </div>
              <p class="insp-desc">{{ getCombustiblePreset(selectedZone.tag).description }}</p>
            </template>
            <template v-else-if="selectedDoor">
              <div class="insp-head">
                <div><span class="insp-badge door">{{ selectedDoor.id }}</span><b>宽 {{ selectedDoor.width.toFixed(2) }}米</b></div>
                <span class="status-tag ok">{{ selectedDoor.isExit ? '有效出口' : '室内门' }}</span>
              </div>
              <p class="insp-desc">耐火极限 {{ selectedDoor.fireRatingSeconds ?? 14 }}秒（{{ selectedDoor.doorMaterial === 'fire_door' ? '防火门' : '普通木门' }}）</p>
            </template>
            <div v-else class="insp-empty">
              <Box :size="17" />
              <span>点击左侧三维模型中的窗户、家具或下方清单，相机将自动飞镜对准该构件便于检查是否错位或杂乱。</span>
            </div>
          </section>

          <section class="panel list-card">
            <div class="tab-bar" role="tablist">
              <button type="button" role="tab" :class="{ active: inspectTab === 'windows' }" @click="inspectTab = 'windows'">窗户 ({{ windows.length }})</button>
              <button type="button" role="tab" :class="{ active: inspectTab === 'furniture' }" @click="inspectTab = 'furniture'">标定家具 ({{ combustibles.length }})</button>
              <button type="button" role="tab" :class="{ active: inspectTab === 'doors' }" @click="inspectTab = 'doors'">门 ({{ doors.length }})</button>
            </div>
            <div v-if="inspectTab === 'windows'" class="scroll-list">
              <button v-for="win in windows" :key="win.id" type="button" class="list-item" :class="{ active: win.id === selectedWindowId }" @click="selectWindow(win.id, true)">
                <span class="dot" :style="{ background: !windowEligibilityMap.get(win.id)?.eligible ? '#94a3b8' : win.usableForEscape ? '#f97316' : '#38bdf8' }" />
                <div class="item-copy">
                  <b>{{ win.id }} · 宽 {{ win.width.toFixed(2) }}米</b>
                  <small>{{ windowEligibilityMap.get(win.id)?.reason ?? (win.usableForEscape ? '已设破窗逃生' : '合标外窗（可设破窗）') }}</small>
                </div>
                <span class="pill" :class="!windowEligibilityMap.get(win.id)?.eligible ? 'muted' : win.usableForEscape ? 'orange' : 'blue'">
                  {{ !windowEligibilityMap.get(win.id)?.eligible ? '锁' : win.usableForEscape ? '破窗' : '可选' }}
                </span>
              </button>
            </div>
            <div v-else-if="inspectTab === 'furniture'" class="scroll-list">
              <div v-if="!combustibles.length" class="empty-tip">尚未在「二维平面图」手动框选家具可燃区；切换上方「智能聚簇」可查看自动去重效果。</div>
              <button v-for="zone in combustibles" :key="zone.id" type="button" class="list-item" :class="{ active: zone.id === selectedZoneId }" @click="selectZone(zone.id, true)">
                <span class="dot" :style="{ background: getCombustiblePreset(zone.tag).color }" />
                <div class="item-copy"><b>{{ zone.id }} · {{ zone.label }}</b><small>{{ zone.width.toFixed(1) }}×{{ zone.depth.toFixed(1) }}米</small></div>
              </button>
            </div>
            <div v-else class="scroll-list">
              <button v-for="door in doors" :key="door.id" type="button" class="list-item" :class="{ active: door.id === selectedDoorId }" @click="selectDoor(door.id, true)">
                <span class="dot" :style="{ background: door.disabled ? '#94a3b8' : door.isExit ? '#10b981' : '#f59e0b' }" />
                <div class="item-copy"><b>{{ door.id }} · {{ door.disabled ? '已停用' : door.isExit ? '有效出口' : '房间门' }}</b><small>宽 {{ door.width.toFixed(2) }}米</small></div>
              </button>
            </div>
          </section>
        </template>

        <section class="panel cta-card">
          <div v-if="saveNotice" class="save-msg"><CheckCircle2 :size="13" /><span>{{ saveNotice }}</span></div>
          <div class="cta-actions">
            <RouterLink to="/plan" class="ghost-link"><DoorOpen :size="14" />二维审核设置</RouterLink>
            <RouterLink to="/report" class="primary-button">演练评估报告 <ArrowRight :size="14" /></RouterLink>
          </div>
        </section>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.sim3d-view { display: flex; flex-direction: column; height: 100%; min-height: 0; overflow: hidden; }
.sim3d-empty { flex: 1; display: grid; place-content: center; justify-items: center; gap: 10px; padding: 48px 24px; text-align: center; color: #475569; }
.sim3d-empty svg { color: #2563eb; }
.sim3d-empty b { color: #0f172a; font-size: 15px; }

.sim3d-workbench { flex: 1 1 0; height: 0; min-height: 0; display: grid; grid-template-columns: minmax(0, 1fr) clamp(325px, 24vw, 390px); gap: 12px; align-items: stretch; }
.stage-panel { display: flex; flex-direction: column; min-height: 0; height: 100%; overflow: hidden; }
.stage-panel :deep(.section-title) { flex-wrap: wrap; gap: 8px 10px; padding: 9px 14px; min-height: 52px; }
.stage-panel :deep(.section-title > div:first-child) { min-width: 170px; }
.stage-panel :deep(.section-title > span) { white-space: nowrap; flex-shrink: 0; }

.viewer-tools { display: flex; align-items: center; gap: 5px; flex-shrink: 0; flex-wrap: wrap; max-width: 100%; }
.viewer-tools button { width: auto; min-width: 28px; height: 28px; display: inline-flex; align-items: center; justify-content: center; gap: 4px; padding: 0 8px; border: 1px solid var(--color-border); border-radius: 5px; background: #fff; color: #475569; font-size: 11px; font-weight: 500; cursor: pointer; white-space: nowrap; flex-shrink: 0; }
.viewer-tools button.active { border-color: #93c5fd; background: #eff6ff; color: #1d4ed8; font-weight: 600; }

.mode-switch { display: inline-flex; padding: 2px; border: 1px solid #cbd5e1; border-radius: 6px; background: #f1f5f9; gap: 2px; }
.mode-switch button { height: 24px; border: 0; background: transparent; color: #475569; padding: 0 9px; border-radius: 4px; }
.mode-switch button.active { background: #2563eb; color: #fff; border-color: transparent; }

.mode-strip { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; padding: 6px 12px; border-top: 1px solid var(--color-border); border-bottom: 1px solid var(--color-border); background: #f8fafc; flex-shrink: 0; }
.strip-label { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; font-weight: 600; color: #334155; margin-right: 2px; white-space: nowrap; }
.mode-strip button { width: auto; height: 25px; display: inline-flex; align-items: center; gap: 4px; padding: 0 8px; border: 1px solid var(--color-border); border-radius: 5px; background: #fff; color: #475569; font-size: 11px; cursor: pointer; white-space: nowrap; flex-shrink: 0; }
.mode-strip button.active { border-color: #2563eb; background: #eff6ff; color: #1d4ed8; font-weight: 600; }
.mode-strip button.fire-btn.active { border-color: #f97316; background: #fff7ed; color: #c2410c; }
.mode-strip button.warn-btn.active { border-color: #f59e0b; background: #fffbeb; color: #b45309; }
.opacity-control { margin-left: auto; display: inline-flex; align-items: center; gap: 5px; font-size: 11px; color: #475569; white-space: nowrap; }
.opacity-control input { width: 68px; accent-color: #2563eb; cursor: pointer; }
.opacity-control b { font: 600 11px var(--font-mono); color: #0f172a; min-width: 32px; text-align: right; }

.stage-wrap { position: relative; flex: 1 1 0; min-height: 0; background: #071525; }
.coord-chip { position: absolute; right: 12px; top: 12px; z-index: 3; padding: 5px 9px; border-radius: 5px; background: rgba(11, 24, 42, 0.86); border: 1px solid rgba(56, 189, 248, 0.35); color: #bae6fd; font: 600 11px var(--font-mono); pointer-events: none; }
.legend-bar { position: absolute; left: 12px; right: 12px; bottom: 10px; z-index: 3; display: flex; flex-wrap: wrap; gap: 10px; padding: 5px 10px; border-radius: 6px; background: rgba(7, 21, 37, 0.84); border: 1px solid rgba(148, 163, 184, 0.24); color: #e2e8f0; font-size: 11px; pointer-events: none; }
.legend-bar span { display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }
.legend-bar i { width: 8px; height: 8px; border-radius: 2px; display: inline-block; }

/* 底部时间轴栏 */
.timeline-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; padding: 7px 12px; border-top: 1px solid var(--color-border); background: #f8fafc; flex-shrink: 0; }
.tl-controls { display: flex; align-items: center; gap: 5px; flex-shrink: 0; }
.tl-play-btn { height: 28px; display: inline-flex; align-items: center; gap: 5px; padding: 0 11px; border: 0; border-radius: 5px; background: #2563eb; color: #fff; font-size: 11px; font-weight: 600; cursor: pointer; white-space: nowrap; }
.tl-play-btn:disabled { opacity: 0.6; cursor: wait; }
.tl-reset-btn { width: 28px; height: 28px; display: inline-flex; align-items: center; justify-content: center; border: 1px solid var(--color-border); border-radius: 5px; background: #fff; color: #475569; cursor: pointer; }
.tl-reset-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.speed-group { display: inline-flex; border: 1px solid var(--color-border); border-radius: 5px; overflow: hidden; background: #fff; }
.speed-group button { height: 26px; padding: 0 7px; border: 0; background: transparent; color: #64748b; font-size: 11px; cursor: pointer; white-space: nowrap; }
.speed-group button.active { background: #eff6ff; color: #1d4ed8; font-weight: 600; }
.tl-scrubber { flex: 1 1 160px; min-width: 140px; display: flex; align-items: center; gap: 8px; }
.tl-clock { font: 600 11px var(--font-mono); color: #0f172a; white-space: nowrap; }
.tl-scrubber input { flex: 1; accent-color: #2563eb; cursor: pointer; }
.tl-metrics { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.m-chip { padding: 3px 7px; border-radius: 4px; font-size: 11px; white-space: nowrap; }
.m-chip.ok { background: #ecfdf5; color: #065f46; }
.m-chip.warn { background: #fffbeb; color: #b45309; }
.m-chip.danger { background: #fef2f2; color: #b91c1c; }
.m-chip.fire { background: #fff7ed; color: #c2410c; }

/* 右侧边栏 */
.sim3d-sidebar { display: flex; flex-direction: column; gap: 8px; min-height: 0; height: 100%; overflow: hidden; }
.config-card { padding: 9px 11px; display: flex; flex-direction: column; gap: 7px; flex-shrink: 0; }
.card-head { display: flex; align-items: baseline; justify-content: space-between; }
.card-head b { font-size: 12px; color: #0f172a; }
.card-head small { font-size: 10px; color: #64748b; }

.fire-pill { display: flex; align-items: center; gap: 8px; padding: 6px 9px; border-radius: 6px; border: 1px solid #fed7aa; background: #fff7ed; color: #9a3412; }
.fire-pill-copy { flex: 1; min-width: 0; }
.fire-pill.unset { border-color: #cbd5e1; background: #f8fafc; color: #64748b; }
.fire-pill svg { color: #f97316; flex-shrink: 0; }
.fire-pill b { display: block; font-size: 11px; }
.fire-pill small { display: block; font-size: 10px; opacity: 0.85; }

.segmented { display: grid; grid-template-columns: repeat(3, 1fr); gap: 4px; }
.segmented button { height: 26px; border: 1px solid var(--color-border); border-radius: 5px; background: #fff; color: #475569; font-size: 11px; cursor: pointer; white-space: nowrap; }
.segmented button.active { border-color: #f97316; background: #fff7ed; color: #c2410c; font-weight: 600; }

.slider-row { display: flex; align-items: center; gap: 7px; font-size: 11px; color: #475569; }
.slider-row span { white-space: nowrap; }
.slider-row b { color: #0f172a; font-family: var(--font-mono); }
.slider-row input { flex: 1; min-width: 0; accent-color: #2563eb; cursor: pointer; }
.mini-btn { height: 22px; display: inline-flex; align-items: center; gap: 3px; padding: 0 7px; border: 1px solid var(--color-border); border-radius: 4px; background: #f8fafc; color: #475569; font-size: 10px; cursor: pointer; white-space: nowrap; }

.manual-strip { display: flex; align-items: center; justify-content: space-between; gap: 6px; font-size: 11px; color: #475569; }
.manual-strip > div { display: inline-flex; gap: 4px; }
.manual-strip button { height: 22px; padding: 0 7px; border: 1px solid var(--color-border); border-radius: 4px; background: #fff; color: #475569; font-size: 10px; cursor: pointer; white-space: nowrap; }
.manual-strip button.active { border-color: #2563eb; background: #eff6ff; color: #1d4ed8; font-weight: 600; }
.manual-strip button.clear-btn { color: #dc2626; border-color: #fecaca; }

.env-mini { display: grid; grid-template-columns: repeat(3, 1fr); gap: 5px; }
.env-mini span { display: inline-flex; align-items: center; justify-content: center; gap: 4px; padding: 4px; border-radius: 5px; background: #f8fafc; border: 1px solid #e2e8f0; font-size: 10px; color: #475569; white-space: nowrap; }
.sim-error { margin: 0; padding: 5px 8px; border-radius: 5px; background: #fef2f2; border: 1px solid #fecaca; color: #b91c1c; font-size: 11px; }
.run-btn { min-height: 34px; font-size: 12px; }

.summary-card { padding: 8px 10px; flex-shrink: 0; }
.summary-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 6px; }
.summary-grid > div { padding: 5px 8px; border-radius: 5px; background: #f8fafc; border: 1px solid #e2e8f0; }
.summary-grid small { display: block; font-size: 10px; color: #64748b; }
.summary-grid b { font: 700 13px var(--font-mono); color: #0f172a; }
.summary-grid .dim { font-style: normal; font-size: 11px; font-weight: 500; color: #64748b; }

.inspector-card { padding: 8px 10px; flex-shrink: 0; }
.insp-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.insp-head > div { display: flex; align-items: center; gap: 6px; font-size: 11px; color: #1e293b; min-width: 0; }
.insp-badge { padding: 2px 7px; border-radius: 4px; font: 700 11px var(--font-mono); flex-shrink: 0; }
.insp-badge.win { background: #fff7ed; color: #c2410c; }
.insp-badge.zone { background: #fef3c7; color: #b45309; }
.insp-badge.door { background: #ecfdf5; color: #065f46; }
.follow-btn { height: 24px; display: inline-flex; align-items: center; gap: 4px; padding: 0 8px; border: 1px solid #bfdbfe; border-radius: 5px; background: #eff6ff; color: #1d4ed8; font-size: 10px; font-weight: 600; cursor: pointer; white-space: nowrap; }
.follow-btn.active { background: #2563eb; color: #fff; border-color: #2563eb; }
.status-tag { padding: 2px 6px; border-radius: 4px; font-size: 10px; font-weight: 600; white-space: nowrap; }
.status-tag.escape { background: #ffedd5; color: #c2410c; }
.status-tag.ok { background: #e0f2fe; color: #0369a1; }
.status-tag.locked { background: #f1f5f9; color: #64748b; }
.insp-desc { margin: 5px 0 0; font-size: 11px; color: #475569; line-height: 1.45; }
.switch-row { display: flex; align-items: center; justify-content: space-between; margin-top: 6px; padding: 5px 8px; border: 1px solid #e2e8f0; border-radius: 5px; background: #f8fafc; font-size: 11px; color: #334155; cursor: pointer; }
.switch-row.locked { opacity: 0.6; cursor: not-allowed; }
.switch-row input { display: none; }
.switch-row i { position: relative; width: 30px; height: 17px; border-radius: 10px; background: #cbd5e1; transition: .16s; }
.switch-row i::after { content: ""; position: absolute; top: 3px; left: 3px; width: 11px; height: 11px; border-radius: 50%; background: #fff; transition: .16s; }
.switch-row input:checked + i { background: #f97316; }
.switch-row input:checked + i::after { left: 16px; }
.insp-empty { display: flex; align-items: center; gap: 8px; font-size: 11px; color: #64748b; line-height: 1.5; }
.insp-empty svg { color: #2563eb; flex-shrink: 0; }

.list-card { flex: 1 1 0; height: 0; min-height: 105px; display: flex; flex-direction: column; overflow: hidden; }
.tab-bar { display: grid; grid-template-columns: repeat(3, 1fr); border-bottom: 1px solid var(--color-border); background: #f8fafc; flex-shrink: 0; }
.tab-bar.tab-bar-4 { grid-template-columns: repeat(4, 1fr); }
.tab-bar button { min-height: 30px; border: 0; border-bottom: 2px solid transparent; background: transparent; color: #64748b; font-size: 11px; font-weight: 600; cursor: pointer; white-space: nowrap; }
.tab-bar button.active { color: #1d4ed8; border-bottom-color: #2563eb; background: #fff; }
.scroll-list { flex: 1 1 0; height: 0; min-height: 0; overflow-y: auto; padding: 6px 8px; display: flex; flex-direction: column; gap: 5px; }

.analysis-block { padding: 7px 8px; border: 1px solid #e2e8f0; border-radius: 6px; background: #fff; display: flex; flex-direction: column; gap: 6px; flex-shrink: 0; }
.ab-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; font-size: 11px; font-weight: 600; color: #0f172a; }
.ab-head > span { display: inline-flex; align-items: center; gap: 5px; }
.ab-head small { color: #64748b; font: 600 10px var(--font-mono); }
.mini-kpi-row { display: grid; grid-template-columns: repeat(3, 1fr); gap: 5px; }
.mini-kpi-row > div { padding: 4px 6px; border-radius: 5px; background: #f8fafc; border: 1px solid #edf2f7; text-align: center; }
.mini-kpi-row small { display: block; font-size: 10px; color: #64748b; }
.mini-kpi-row b { display: block; font: 700 11px var(--font-mono); color: #0f172a; }
.hrr-spark { width: 100%; height: 62px; display: block; background: #f8fafc; border-radius: 5px; border: 1px solid #edf2f7; }
.ab-deltas { display: grid; grid-template-columns: repeat(3, 1fr); gap: 5px; }
.ab-deltas > div { padding: 5px 6px; border-radius: 5px; background: #f8fafc; border: 1px solid #edf2f7; text-align: center; }
.ab-deltas small { display: block; font-size: 10px; color: #64748b; }
.ab-deltas b { display: block; font: 700 12px var(--font-mono); color: #0f172a; }
.ab-deltas em { display: block; font-style: normal; font: 600 10px var(--font-mono); color: #dc2626; }
.ab-deltas em.good { color: #059669; }
.ab-tip { margin: 0; font-size: 10px; color: #64748b; line-height: 1.45; }

.ev-item { display: flex; align-items: flex-start; gap: 7px; padding: 6px 8px; border-radius: 6px; border: 1px solid #e2e8f0; background: #fff; flex-shrink: 0; }
.ev-item.fire, .ev-item.burn_through, .ev-item.combustible { border-color: #fed7aa; background: #fffaf5; }
.ev-item.window { border-color: #bae6fd; background: #f0f9ff; }
.ev-item.done { border-color: #a7f3d0; background: #ecfdf5; }
.ev-t { padding: 2px 5px; border-radius: 4px; background: #f1f5f9; color: #334155; font: 600 10px var(--font-mono); white-space: nowrap; }
.ev-item b { display: block; font-size: 11px; color: #0f172a; }
.ev-item small { display: block; font-size: 10px; color: #64748b; line-height: 1.35; }

.list-item { display: flex; align-items: center; gap: 8px; width: 100%; padding: 6px 8px; border: 1px solid #edf2f7; border-radius: 6px; background: #fff; text-align: left; cursor: pointer; flex-shrink: 0; }
.list-item:hover { background: #f8fbff; border-color: #cbd5e1; }
.list-item.active { background: #eff6ff; border-color: #93c5fd; }
.dot { width: 8px; height: 8px; border-radius: 2px; flex-shrink: 0; }
.item-copy { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.item-copy b { font-size: 11px; color: #1e293b; }
.item-copy small { font-size: 10px; color: #64748b; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.pill { padding: 2px 6px; border-radius: 4px; font-size: 10px; font-weight: 600; white-space: nowrap; }
.pill.orange { background: #ffedd5; color: #c2410c; }
.pill.blue { background: #e0f2fe; color: #0369a1; }
.pill.muted { background: #f1f5f9; color: #64748b; }
.empty-tip { padding: 12px 10px; font-size: 11px; color: #64748b; line-height: 1.55; text-align: center; }

.cta-card { padding: 7px 10px; flex-shrink: 0; }
.save-msg { display: flex; align-items: center; gap: 5px; margin-bottom: 5px; font-size: 11px; color: #047857; }
.cta-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
.ghost-link { min-height: 30px; display: inline-flex; align-items: center; justify-content: center; gap: 4px; border: 1px solid #bfdbfe; border-radius: 6px; background: #eff6ff; color: #1d4ed8; font-size: 11px; font-weight: 600; text-decoration: none; white-space: nowrap; }
.cta-actions .primary-button { min-height: 30px; font-size: 11px; padding: 0 8px; white-space: nowrap; }

@media (max-width: 1024px) {
  .sim3d-view { height: auto; }
  .sim3d-workbench { grid-template-columns: 1fr; height: auto; }
  .stage-wrap { height: 460px; }
  .list-card { max-height: 320px; }
}
</style>

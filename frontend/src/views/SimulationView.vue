<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import {
  AlertTriangle,
  ArrowRight,
  Ban,
  Clock3,
  DoorClosed,
  Flame,
  Gauge,
  GitCompareArrows,
  Hand,
  Maximize2,
  MousePointerClick,
  PackagePlus,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  Settings2,
  ShieldCheck,
  Sparkles,
  Trash2,
  UserPlus,
  Users,
  Wind,
  ZoomIn,
  ZoomOut,
} from 'lucide-vue-next'
import SectionTitle from '../components/SectionTitle.vue'
import StepNav from '../components/StepNav.vue'
import SimulationCanvas, { type CrowdRenderMode, type SimToolMode } from '../components/SimulationCanvas.vue'
import {
  generateSimulationOccupants,
  runSimulation2D,
  type SimOccupantItem,
  type SimRoomBreakdown,
  type SimulationRunResponse,
} from '../services/simulation-api'
import { advancePlayback, flowAt } from '../services/simulation-playback'
import { cloudBuildingId, importedBuildingModel, importedFileName } from '../stores/cad-import'
import { recordSimulationResult } from '../stores/simulation-result'
import {
  isSemanticModelV2,
  type CombustibleTag,
  type PlanCombustibleZone,
  type PlanPoint,
} from '../types/building-model'
import { COMBUSTIBLE_TAG_PRESETS, createCombustibleZone } from '../utils/combustible-tags'
import { evaluateWindowEscape } from '../utils/window-eligibility'

type RunState = 'ready' | 'computing' | 'running' | 'paused' | 'done'

interface BaselineSnapshot {
  label: string
  durationSeconds: number
  evacuationRate: number
  trappedTotal: number
  maxFedPct: number
  score: number
}

const canvasRef = ref<InstanceType<typeof SimulationCanvas>>()
const simState = ref<RunState>('ready')
const simError = ref('')
const toolMode = ref<SimToolMode>('fire')
const drawCombustibleTag = ref<CombustibleTag>('sofa_bed')
const crowdRenderMode = ref<CrowdRenderMode>('hybrid')
const showSmoke = ref(true)
const speed = ref(1)
const zoomPercent = ref(100)
const hoverPoint = ref<PlanPoint | null>(null)
const selectedAgentId = ref<string | null>(null)

// Scene config
const intensity = ref<'较小' | '中等' | '猛烈'>('中等')
const totalAutoPeople = ref(24)
const slowRatioPercent = ref(18)
const seed = ref(42)
const manualProfile = ref<'adult' | 'slow'>('adult')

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

const model = computed(() => importedBuildingModel.value)
const semantic = computed(() => {
  const s = model.value?.semantic
  return s && isSemanticModelV2(s) ? s : null
})
const plan = computed(() => semantic.value?.plan ?? null)
const hasPlan = computed(() => Boolean(plan.value && plan.value.walls.length))
const modelTitle = computed(() => (importedFileName.value || model.value?.source.fileName || '未命名建筑').replace(/\.[^.]+$/, ''))

const combinedOccupants = computed<SimOccupantItem[]>(() => [
  ...autoOccupants.value,
  ...manualOccupants.value,
])

const totalPeopleCount = computed(() => combinedOccupants.value.length)

const frames = computed(() => simResult.value?.frames ?? [])
const frameIndex = computed(() => {
  if (!frames.value.length) return 0
  return Math.max(0, Math.min(frames.value.length - 1, Math.floor(playheadFloat.value)))
})
const currentFlow = computed(() => flowAt(frames.value, frameIndex.value, simResult.value?.flowVectors ?? []))
const interpAlpha = computed(() => Math.max(0, Math.min(1, playheadFloat.value - frameIndex.value)))
const currentFrame = computed(() => {
  if (!frames.value.length) return null
  return frames.value[frameIndex.value] ?? null
})
const nextFrame = computed(() => {
  if (!frames.value.length) return null
  const nxt = Math.min(frames.value.length - 1, frameIndex.value + 1)
  return frames.value[nxt] ?? null
})

const selectedAgentInfo = computed(() => {
  if (!selectedAgentId.value || !currentFrame.value) return null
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
})

const progressRatio = computed(() => {
  if (frames.value.length <= 1) return 0
  return playheadFloat.value / (frames.value.length - 1)
})

const currentTimeSec = computed(() => currentFrame.value?.t ?? 0)
const timeText = computed(() => {
  const sec = Math.round(currentTimeSec.value)
  return `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(sec % 60).padStart(2, '0')}`
})

const evacuatedNow = computed(() => currentFrame.value?.evacuatedCount ?? 0)
const exposedNow = computed(() => currentFrame.value?.exposedCount ?? 0)
const trappedNow = computed(() => currentFrame.value?.trappedCount ?? 0)
const hrrNowKw = computed(() => currentFrame.value?.hrrKw ?? 0)
const fireAreaNow = computed(() => currentFrame.value?.fireAreaM2 ?? 0)
const smokeAreaNow = computed(() => currentFrame.value?.smokeAreaM2 ?? 0)

const activeFireRoomLabel = computed(() => {
  if (!fireOrigin.value || !plan.value) return '未设置（点击图面放置）'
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

const hrrPolyline = computed(() => {
  if (!frames.value.length) return ''
  const maxHrr = Math.max(500, simResult.value?.peakHrrKw ?? 1000)
  return frames.value
    .map((f, idx) => {
      const x = (idx / Math.max(1, frames.value.length - 1)) * 220
      const y = 52 - (f.hrrKw / maxHrr) * 46
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')
})

const visibleEvents = computed(() => {
  const all = simResult.value?.events ?? []
  if (!currentFrame.value && simState.value === 'ready') return []
  const now = simState.value === 'done' ? Number.MAX_SAFE_INTEGER : currentTimeSec.value + 0.1
  return all.filter((item) => item.t <= now)
})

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

  // Default recommended people by total area
  const area = p.rooms.reduce((sum, r) => sum + Math.max(0, r.area ?? 0), 0)
  totalAutoPeople.value = area > 0 ? Math.max(10, Math.min(80, Math.round(area / 4.2))) : 20

  // Default fire origin in the first non-stair enclosed room or center
  const targetRoom = p.rooms.find((r) => !r.label.includes('楼梯') && r.centroid) ?? p.rooms[0]
  if (targetRoom?.centroid) {
    fireOrigin.value = { x: targetRoom.centroid.x, z: targetRoom.centroid.z }
  } else {
    fireOrigin.value = {
      x: (p.bounds.minX + p.bounds.maxX) / 2,
      z: (p.bounds.minZ + p.bounds.maxZ) / 2,
    }
  }
  manualOccupants.value = []
  void refreshAutoOccupants()
}

watch(plan, () => {
  if (hasPlan.value) initializeFromPlan()
}, { immediate: true })

let debounceTimer = 0
watch([totalAutoPeople, slowRatioPercent, seed], () => {
  if (!hasPlan.value) return
  window.clearTimeout(debounceTimer)
  debounceTimer = window.setTimeout(() => {
    resetToSetup()
    void refreshAutoOccupants()
  }, 180)
})

function stopPlayback() {
  if (playRaf) window.cancelAnimationFrame(playRaf)
  playRaf = 0
  lastRafTs = 0
}

function resetToSetup() {
  stopPlayback()
  simState.value = 'ready'
  playheadFloat.value = 0
  selectedAgentId.value = null
  simResult.value = null
}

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
    simError.value = '请先在右侧 2D 平面图上点击设置一个起火点'
    return
  }
  if (!combinedOccupants.value.length) {
    simError.value = '当前人数为 0，请调整人数滑块或点击图面添加人员'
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
    recordSimulationResult(res, modelTitle.value)
    playheadFloat.value = 0
    startPlaybackLoop()
  } catch (err) {
    simState.value = 'ready'
    simError.value = err instanceof Error ? err.message : '后端推演服务连接失败，请确认 FastAPI 服务已启动'
  }
}

function pauseSimulation() {
  stopPlayback()
  simState.value = 'paused'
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

function onRemovePerson(id: string) {
  resetToSetup()
  if (manualOccupants.value.some((item) => item.id === id)) {
    manualOccupants.value = manualOccupants.value.filter((item) => item.id !== id)
  } else {
    autoOccupants.value = autoOccupants.value.filter((item) => item.id !== id)
  }
}

function onToggleDoor(doorId: string) {
  resetToSetup()
  if (blockedDoorIds.value.includes(doorId)) {
    blockedDoorIds.value = blockedDoorIds.value.filter((id) => id !== doorId)
  } else {
    blockedDoorIds.value = [...blockedDoorIds.value, doorId]
  }
}

function onToggleWindow(windowId: string) {
  resetToSetup()
  simError.value = ''
  if (escapableWindowIds.value.includes(windowId)) {
    escapableWindowIds.value = escapableWindowIds.value.filter((id) => id !== windowId)
    return
  }
  const win = plan.value?.windows.find((w) => w.id === windowId)
  if (!win) return
  const check = evaluateWindowEscape(win, plan.value, plan.value?.floorLevel ?? 1)
  if (!check.eligible) {
    simError.value = `${windowId} 不可设为破窗逃生：${check.reason}`
    return
  }
  escapableWindowIds.value = [...escapableWindowIds.value, windowId]
}

function rerollPositions() {
  seed.value = Math.floor(Math.random() * 9000) + 100
}

function onAddCombustible(payload: { x: number; z: number; width: number; depth: number; tag: CombustibleTag }) {
  resetToSetup()
  const nextZone = createCombustibleZone(payload.tag, payload.x, payload.z, payload.width, payload.depth, simCombustibles.value, { source: 'sim_quick' })
  simCombustibles.value = [...simCombustibles.value, nextZone]
  void refreshAutoOccupants()
}

function onRemoveCombustible(zoneId: string) {
  resetToSetup()
  simCombustibles.value = simCombustibles.value.filter((z) => z.id !== zoneId)
  void refreshAutoOccupants()
}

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

function onScrub(event: Event) {
  if (!frames.value.length) return
  stopPlayback()
  simState.value = 'paused'
  playheadFloat.value = Number((event.target as HTMLInputElement).value)
}

onBeforeUnmount(() => {
  stopPlayback()
  window.clearTimeout(debounceTimer)
})
</script>

<template>
  <div class="page-content simulation-view">
    <div class="page-heading">
      <div>
        <StepNav />
        <h2>2D 火灾疏散智能推演</h2>
        <p>融合自动房间人员分布与画布点放、鼠标选定起火点、t² 火势成长蔓延、电梯禁行与可破窗应急逃生。</p>
      </div>
    </div>

    <section v-if="!hasPlan" class="panel sim-empty">
      <Flame :size="36" />
      <b>暂无可推演的二维平面图</b>
      <p>请先在「AI 图纸解析」上传 DXF 图纸并核对出口与门窗设置，再进入 2D 疏散模拟。</p>
      <RouterLink to="/blueprint" class="primary-button">去上传图纸 <ArrowRight :size="16" /></RouterLink>
    </section>

    <div v-else class="sim-workbench">
      <!-- 左侧配置栏：火源、人员生成（方案1+3）、门窗策略 -->
      <aside class="sim-left-col">
        <section class="panel config-card">
          <SectionTitle title="灾情与人员配置" subtitle="支持方案1自动 + 方案3手动点放"><Settings2 :size="17" /></SectionTitle>

          <div class="field-block">
            <span class="field-label">当前起火位置（点图可直接切换）</span>
            <div class="fire-pill" :class="{ unset: !fireOrigin }">
              <Flame :size="15" />
              <div>
                <b>{{ activeFireRoomLabel }}</b>
                <small v-if="fireOrigin">X {{ fireOrigin.x.toFixed(2) }} m · Z {{ fireOrigin.z.toFixed(2) }} m</small>
              </div>
            </div>
          </div>

          <div class="field-block">
            <span class="field-label">火灾成长速率（t² 曲线）</span>
            <div class="segmented" role="group" aria-label="火灾强度选择">
              <button
                v-for="item in (['较小', '中等', '猛烈'] as const)"
                :key="item"
                type="button"
                :class="{ active: intensity === item }"
                @click="intensity = item; resetToSetup()"
              >
                {{ item }}
              </button>
            </div>
          </div>

          <div class="field-block">
            <div class="field-head">
              <span class="field-label">基础自动人数（方案1 面积加权）</span>
              <button type="button" class="mini-text-btn" title="按相同人数重新随机站位" @click="rerollPositions">
                <RefreshCw :size="12" />重随机
              </button>
            </div>
            <div class="range-value">
              <input v-model.number="totalAutoPeople" type="range" min="0" max="150" aria-label="基础自动人数" />
              <b>{{ totalAutoPeople }} 人</b>
            </div>
          </div>

          <div class="field-block">
            <div class="field-head">
              <span class="field-label">行动较慢人群占比（老幼/慢速）</span>
              <b class="inline-val">{{ slowRatioPercent }}%</b>
            </div>
            <div class="range-value">
              <input v-model.number="slowRatioPercent" type="range" min="0" max="50" step="2" aria-label="慢速人群比例" />
            </div>
          </div>

          <div class="field-block manual-box">
            <div class="field-head">
              <span class="field-label">手动点放人员（方案3 · {{ manualOccupants.length }} 人）</span>
              <button v-if="manualOccupants.length" type="button" class="mini-text-btn danger" @click="manualOccupants = []; resetToSetup()">清空</button>
            </div>
            <div class="manual-row">
              <button
                type="button"
                class="pill-toggle"
                :class="{ active: manualProfile === 'adult' }"
                @click="manualProfile = 'adult'"
              >青壮年</button>
              <button
                type="button"
                class="pill-toggle"
                :class="{ active: manualProfile === 'slow' }"
                @click="manualProfile = 'slow'"
              >老幼慢速</button>
              <button
                type="button"
                class="pill-toggle accent"
                :class="{ active: toolMode === 'add-person' }"
                @click="toolMode = 'add-person'"
              ><UserPlus :size="13" />点图加人</button>
            </div>
          </div>

          <div class="env-badges">
            <span><DoorClosed :size="13" /> 封门：<b>{{ blockedDoorIds.length }}</b></span>
            <span><Wind :size="13" /> 破窗：<b>{{ escapableWindowIds.length }}</b></span>
            <span><PackagePlus :size="13" /> 可燃区：<b>{{ simCombustibles.length }}</b></span>
            <span><Ban :size="13" /> 电梯：<b>禁行</b></span>
          </div>

          <p v-if="simError" class="sim-error" role="alert">{{ simError }}</p>

          <button
            v-if="simState === 'ready' || simState === 'done'"
            type="button"
            class="primary-button full"
            @click="startOrResumeSimulation"
          >
            <Play :size="16" fill="currentColor" />
            {{ simState === 'done' ? '重新播放推演' : '启动 2D 疏散推演' }}
          </button>
          <button
            v-else-if="simState === 'computing'"
            type="button"
            class="primary-button full"
            disabled
          >
            正在计算火势与势场...
          </button>
          <button
            v-else-if="simState === 'running'"
            type="button"
            class="danger-button full"
            @click="pauseSimulation"
          >
            <Pause :size="16" fill="currentColor" />暂停推演
          </button>
          <button
            v-else
            type="button"
            class="primary-button full"
            @click="startOrResumeSimulation"
          >
            <Play :size="16" fill="currentColor" />继续推演
          </button>
        </section>

        <section class="panel algo-note">
          <div>
            <Gauge :size="18" />
            <span>
              <b>t² 火成长 + 多出口动态势场</b>
              <small>撞墙受阻 · 穿门扩散 · 门宽排队</small>
            </span>
          </div>
          <em>{{ simResult ? `计算耗时 ${simResult.computeMs} ms · 共 ${totalPeopleCount} 人` : `就绪 · 共 ${totalPeopleCount} 人` }}</em>
        </section>
      </aside>

      <!-- 中央 2D 交互主画布 -->
      <section class="panel sim-center-stage">
        <div class="stage-toolbar">
          <div class="tool-group" role="group" aria-label="画布交互工具">
            <button type="button" :class="{ active: toolMode === 'fire' }" @click="toolMode = 'fire'">
              <Flame :size="14" />放火点
            </button>
            <button type="button" :class="{ active: toolMode === 'add-person' }" @click="toolMode = 'add-person'">
              <UserPlus :size="14" />加/删人员
            </button>
            <button type="button" :class="{ active: toolMode === 'toggle-portal' }" @click="toolMode = 'toggle-portal'">
              <MousePointerClick :size="14" />封门/破窗
            </button>
            <button type="button" :class="{ active: toolMode === 'draw-combustible' }" @click="toolMode = 'draw-combustible'">
              <PackagePlus :size="14" />标可燃物
            </button>
            <button type="button" :class="{ active: toolMode === 'pan' }" @click="toolMode = 'pan'">
              <Hand :size="14" />平移/追踪
            </button>
          </div>

          <div class="view-group">
            <div class="render-switch" role="group" aria-label="人群视图模式">
              <button type="button" :class="{ active: crowdRenderMode === 'agents' }" @click="crowdRenderMode = 'agents'">个体点</button>
              <button type="button" :class="{ active: crowdRenderMode === 'hybrid' }" @click="crowdRenderMode = 'hybrid'">混合</button>
              <button type="button" :class="{ active: crowdRenderMode === 'flow-density' }" @click="crowdRenderMode = 'flow-density'">流线热力</button>
            </div>
            <label class="smoke-chip">
              <input v-model="showSmoke" type="checkbox" />
              <span>烟气</span>
            </label>
            <div class="zoom-btns">
              <button type="button" aria-label="缩小" @click="canvasRef?.zoomOut()"><ZoomOut :size="14" /></button>
              <button type="button" aria-label="放大" @click="canvasRef?.zoomIn()"><ZoomIn :size="14" /></button>
              <button type="button" aria-label="适配全屏" @click="canvasRef?.fitView()"><Maximize2 :size="14" /></button>
            </div>
            <div class="sim-clock">
              <Clock3 :size="15" />
              <b>{{ timeText }}</b>
            </div>
          </div>
        </div>

        <div v-if="toolMode === 'draw-combustible'" class="quick-tag-bar">
          <span>拖拽框选可燃物（右键删除）：</span>
          <button
            v-for="preset in COMBUSTIBLE_TAG_PRESETS"
            :key="preset.tag"
            type="button"
            :class="{ active: drawCombustibleTag === preset.tag }"
            @click="drawCombustibleTag = preset.tag"
          >
            <i :style="{ background: preset.color }" />{{ preset.shortLabel }}
          </button>
          <button v-if="simCombustibles.length" type="button" class="clear-zones-btn" @click="simCombustibles = []; resetToSetup(); void refreshAutoOccupants()">
            <Trash2 :size="11" />清空 ({{ simCombustibles.length }})
          </button>
        </div>

        <div class="sim-canvas-wrap">
          <SimulationCanvas
            ref="canvasRef"
            :plan="plan"
            :fire-origin="fireOrigin"
            :occupants="combinedOccupants"
            :combustibles="simCombustibles"
            :tool-mode="toolMode"
            :draw-combustible-tag="drawCombustibleTag"
            :crowd-render-mode="crowdRenderMode"
            :blocked-door-ids="blockedDoorIds"
            :escapable-window-ids="escapableWindowIds"
            :current-frame="currentFrame"
            :next-frame="nextFrame"
            :interp-alpha="interpAlpha"
            :frames="frames"
            :current-frame-index="frameIndex"
            :selected-agent-id="selectedAgentId"
            :flow-vectors="currentFlow"
            :density-hotspots="simResult?.densityHotspots ?? []"
            :cell-size="simResult?.cellSize ?? 0.25"
            :show-smoke="showSmoke"
            :is-running="simState === 'running'"
            @hover="hoverPoint = $event"
            @zoom-change="zoomPercent = $event"
            @set-fire="onSetFire"
            @add-person="onAddPerson"
            @remove-person="onRemovePerson"
            @toggle-door="onToggleDoor"
            @toggle-window="onToggleWindow"
            @select-agent="selectedAgentId = $event"
            @add-combustible="onAddCombustible"
            @remove-combustible="onRemoveCombustible"
          />

          <div v-if="selectedAgentInfo" class="agent-tracker-pill">
            <b>追踪 {{ selectedAgentInfo.id }}</b>
            <span>状态：{{ selectedAgentInfo.stateLabel }}</span>
            <span>FED毒气：{{ selectedAgentInfo.fedPct }}%</span>
            <span v-if="selectedAgentInfo.breakPct > 0">破窗：{{ selectedAgentInfo.breakPct }}%</span>
            <button type="button" @click="selectedAgentId = null">×</button>
          </div>

          <div class="canvas-legend">
            <span><i style="background:#10b981" />安全出口</span>
            <span><i style="background:#fb923c" />破窗逃生</span>
            <span><i style="background:#ef4444" />电梯禁行</span>
            <span><i style="background:#38bdf8" />自动人员</span>
            <span><i style="background:#c084fc" />手动加人</span>
            <span><i style="background:#f97316" />明火热区</span>
            <span class="coord-text">
              {{ hoverPoint ? `X ${hoverPoint.x.toFixed(1)}m · Z ${hoverPoint.z.toFixed(1)}m` : `缩放 ${zoomPercent}%` }}
            </span>
          </div>
        </div>

        <div class="sim-playback">
          <button
            type="button"
            class="ctrl-btn"
            :aria-label="simState === 'running' ? '暂停' : '开始或继续'"
            @click="simState === 'running' ? pauseSimulation() : startOrResumeSimulation()"
          >
            <Pause v-if="simState === 'running'" :size="15" />
            <Play v-else :size="15" />
          </button>
          <button type="button" class="ctrl-btn" aria-label="重置推演" @click="resetToSetup">
            <RotateCcw :size="15" />
          </button>
          <input
            class="scrub-slider"
            type="range"
            min="0"
            :max="Math.max(0, frames.length - 1)"
            :value="frameIndex"
            :disabled="!frames.length"
            aria-label="推演时间轴"
            @input="onScrub"
          />
          <span class="progress-pct">{{ Math.round(progressRatio * 100) }}%</span>
          <select v-model.number="speed" class="speed-select" aria-label="倍速">
            <option :value="0.5">0.5×</option>
            <option :value="1">1.0×</option>
            <option :value="2">2.0×</option>
            <option :value="4">4.0×</option>
          </select>
        </div>
      </section>

      <!-- 右侧态势遥测与火势增长曲线 -->
      <aside class="sim-right-col">
        <div class="kpi-strip">
          <div class="kpi-box teal">
            <span><Users :size="14" />已安全撤离</span>
            <b>{{ evacuatedNow }}<small>/{{ totalPeopleCount }}</small></b>
          </div>
          <div class="kpi-box amber">
            <span><AlertTriangle :size="14" />烟气波及</span>
            <b>{{ exposedNow }}<small>人</small></b>
          </div>
          <div class="kpi-box red">
            <span><Flame :size="14" />滞留受困</span>
            <b>{{ trappedNow }}<small>人</small></b>
          </div>
        </div>

        <section class="panel fire-growth-card">
          <SectionTitle title="火势增长与过火态势" :subtitle="`${intensity} · 热释放率 HRR`" tag="t² MODEL" />
          <div class="fire-stats-row">
            <div><small>当前火功率</small><b>{{ Math.round(hrrNowKw) }} kW</b></div>
            <div><small>明火覆盖</small><b>{{ fireAreaNow }} m²</b></div>
            <div><small>浓烟覆盖</small><b>{{ smokeAreaNow }} m²</b></div>
          </div>
          <svg class="hrr-spark" viewBox="0 0 220 56" preserveAspectRatio="none" aria-label="火势功率成长曲线">
            <line x1="0" y1="52" x2="220" y2="52" stroke="#e2e8f0" stroke-width="1" />
            <polyline v-if="hrrPolyline" fill="none" stroke="#ef4444" stroke-width="2" :points="hrrPolyline" />
            <text v-else x="110" y="32" text-anchor="middle" fill="#94a3b8" font-size="10">启动推演后绘制实时火势成长曲线</text>
          </svg>
        </section>

        <section class="panel exit-breakdown-card">
          <SectionTitle title="出口与破窗分流统计" subtitle="各出口实际通过人数" />
          <div v-if="simResult?.exitBreakdown.length" class="exit-bars">
            <div v-for="item in simResult.exitBreakdown" :key="item.id" class="exit-bar-row">
              <span>
                <b>{{ item.id }}</b>
                <small>{{ item.kind === 'breakable_window' ? '破窗' : item.kind === 'stair_exit' ? '楼梯口' : '出口' }}{{ item.blocked ? ' · 已封堵' : '' }}</small>
              </span>
              <div class="bar-track">
                <i :class="{ window: item.kind === 'breakable_window', blocked: item.blocked }" :style="{ width: `${Math.min(100, (item.count / Math.max(1, totalPeopleCount)) * 100)}%` }"></i>
              </div>
              <em>{{ item.count }}人</em>
            </div>
          </div>
          <div v-else class="empty-sub">推演运行后统计楼梯出口与应急破窗分流比例</div>
        </section>

        <section class="panel event-feed-card">
          <SectionTitle title="实时演练事件流" tag="LIVE" />
          <div v-if="visibleEvents.length" class="feed-list">
            <div v-for="(ev, idx) in visibleEvents" :key="idx" class="feed-item" :class="ev.kind">
              <span class="ev-time">{{ ev.t.toFixed(1) }}s</span>
              <div>
                <b>{{ ev.title }}</b>
                <p>{{ ev.detail }}</p>
              </div>
            </div>
          </div>
          <div v-else class="empty-sub">
            <Sparkles :size="15" />
            <span>点击「启动 2D 疏散推演」，实时记录火情报警、烟火封门、改道与破窗逃生。</span>
          </div>
        </section>

        <section v-if="simResult" class="panel ab-compare-card">
          <div class="ab-head">
            <span><GitCompareArrows :size="14" />方案 A/B 对比</span>
            <button type="button" class="mini-text-btn" @click="saveCurrentAsBaseline">
              {{ baselineSnapshot ? '覆盖设为基准' : '设为对比基准' }}
            </button>
          </div>
          <div v-if="baselineSnapshot" class="ab-deltas">
            <div>
              <small>疏散耗时</small>
              <b>{{ simResult.durationSeconds.toFixed(1) }}s</b>
              <em :class="{ good: simResult.durationSeconds <= baselineSnapshot.durationSeconds }">
                {{ (simResult.durationSeconds - baselineSnapshot.durationSeconds) >= 0 ? '+' : '' }}{{ (simResult.durationSeconds - baselineSnapshot.durationSeconds).toFixed(1) }}s
              </em>
            </div>
            <div>
              <small>安全疏散率</small>
              <b>{{ simResult.evacuationRate }}%</b>
              <em :class="{ good: simResult.evacuationRate >= baselineSnapshot.evacuationRate }">
                {{ (simResult.evacuationRate - baselineSnapshot.evacuationRate) >= 0 ? '+' : '' }}{{ (simResult.evacuationRate - baselineSnapshot.evacuationRate).toFixed(1) }}%
              </em>
            </div>
            <div>
              <small>峰值 FED</small>
              <b>{{ simResult.maxFedPct ?? 0 }}%</b>
              <em :class="{ good: (simResult.maxFedPct ?? 0) <= baselineSnapshot.maxFedPct }">
                {{ ((simResult.maxFedPct ?? 0) - baselineSnapshot.maxFedPct) >= 0 ? '+' : '' }}{{ (simResult.maxFedPct ?? 0) - baselineSnapshot.maxFedPct }}%
              </em>
            </div>
          </div>
          <p v-else class="ab-hint">点击「设为对比基准」可保留本轮指标，调整破窗/防火门/家具后直接比较效果差值。</p>
        </section>

        <RouterLink v-if="simResult" to="/report" class="primary-button full">
          查看本次真实评估报告 <ShieldCheck :size="16" />
        </RouterLink>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.simulation-view { display: flex; flex-direction: column; height: 100%; min-height: 0; overflow: hidden; }
.sim-empty { flex: 1; display: grid; place-content: center; justify-items: center; gap: 10px; padding: 48px 24px; color: #475569; text-align: center; }
.sim-empty svg { color: #ef4444; }
.sim-empty b { color: #0f172a; font-size: 15px; }

.sim-workbench { flex: 1 1 0; height: 0; min-height: 0; display: grid; grid-template-columns: clamp(260px, 19vw, 315px) minmax(0, 1fr) clamp(260px, 19vw, 320px); grid-template-rows: minmax(0, 1fr); gap: 12px; align-items: stretch; }
.sim-left-col, .sim-right-col { display: flex; flex-direction: column; gap: 10px; min-height: 0; overflow-y: auto; }
.config-card { padding-bottom: 12px; }
.field-block { margin: 10px 13px 0; }
.field-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.field-label { display: block; color: #334155; font-size: 11px; font-weight: 600; }
.inline-val { color: #1d4ed8; font: 600 11px var(--font-mono); }
.mini-text-btn { display: inline-flex; align-items: center; gap: 3px; border: 0; background: transparent; color: #2563eb; font-size: 11px; cursor: pointer; }
.mini-text-btn.danger { color: #dc2626; }

.fire-pill { display: flex; align-items: center; gap: 8px; margin-top: 5px; padding: 8px 10px; border: 1px solid #fecaca; border-radius: 6px; background: #fef2f2; color: #dc2626; }
.fire-pill.unset { border-color: #cbd5e1; background: #f8fafc; color: #64748b; }
.fire-pill b { display: block; color: #7f1d1d; font-size: 12px; }
.fire-pill small { display: block; color: #b91c1c; font: 11px var(--font-mono); }

.segmented { display: grid; grid-template-columns: repeat(3, 1fr); margin-top: 5px; }
.segmented button { min-height: 32px; border: 1px solid var(--color-border); background: #fff; color: #475569; font-size: 11px; font-weight: 500; cursor: pointer; }
.segmented button:first-child { border-radius: 5px 0 0 5px; }
.segmented button:last-child { border-radius: 0 5px 5px 0; }
.segmented button.active { border-color: #f87171; background: #fef2f2; color: #b91c1c; font-weight: 600; }

.range-value { display: flex; align-items: center; gap: 8px; margin-top: 4px; }
.range-value input { flex: 1; accent-color: #0f766e; cursor: pointer; }
.range-value b { min-width: 44px; text-align: right; color: #0f172a; font: 600 11px var(--font-mono); }

.manual-box { padding: 8px 10px; border: 1px dashed #cbd5e1; border-radius: 6px; background: #f8fafc; }
.manual-row { display: grid; grid-template-columns: 1fr 1fr 1.25fr; gap: 5px; margin-top: 6px; }
.pill-toggle { min-height: 28px; display: inline-flex; align-items: center; justify-content: center; gap: 3px; padding: 0 6px; border: 1px solid var(--color-border); border-radius: 5px; background: #fff; color: #475569; font-size: 11px; cursor: pointer; }
.pill-toggle.active { border-color: #2563eb; background: #eff6ff; color: #1d4ed8; font-weight: 600; }
.pill-toggle.accent.active { border-color: #9333ea; background: #faf5ff; color: #7e22ce; }

.env-badges { display: flex; flex-wrap: wrap; gap: 8px; margin: 10px 13px; padding: 7px 9px; border-radius: 6px; background: #f1f5f9; color: #475569; font-size: 11px; }
.env-badges span { display: inline-flex; align-items: center; gap: 4px; }
.env-badges b { color: #0f172a; font-family: var(--font-mono); }
.sim-error { margin: 0 13px 8px; padding: 7px 9px; border-radius: 5px; background: #fef2f2; color: #b91c1c; font-size: 11px; }
.config-card > .full { width: calc(100% - 26px); margin: 0 13px; }

.algo-note { padding: 10px 12px; }
.algo-note > div { display: flex; align-items: center; gap: 8px; color: #0f766e; }
.algo-note b { display: block; color: #0f172a; font-size: 11px; }
.algo-note small { display: block; color: #64748b; font-size: 11px; }
.algo-note em { display: block; margin-top: 7px; padding-top: 7px; border-top: 1px solid var(--color-border); color: #047857; font: 500 11px var(--font-mono); }

.sim-center-stage { display: flex; flex-direction: column; min-height: 0; overflow: hidden; }
.stage-toolbar { min-height: 48px; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; padding: 7px 12px; border-bottom: 1px solid var(--color-border); background: #fff; }
.tool-group, .view-group, .render-switch, .zoom-btns { display: inline-flex; align-items: center; gap: 5px; }
.tool-group button, .render-switch button, .zoom-btns button { min-height: 30px; display: inline-flex; align-items: center; gap: 4px; padding: 0 9px; border: 1px solid var(--color-border); border-radius: 5px; background: #fff; color: #475569; font-size: 11px; font-weight: 500; cursor: pointer; transition: .14s; }
.tool-group button:hover, .render-switch button:hover, .zoom-btns button:hover { background: #f8fafc; border-color: #94a3b8; }
.tool-group button.active { border-color: #0f766e; background: #f0fdfa; color: #0f766e; font-weight: 600; }
.render-switch button.active { border-color: #2563eb; background: #eff6ff; color: #1d4ed8; font-weight: 600; }
.smoke-chip { display: inline-flex; align-items: center; gap: 4px; padding: 0 8px; min-height: 30px; border: 1px solid var(--color-border); border-radius: 5px; font-size: 11px; color: #334155; cursor: pointer; }
.sim-clock { display: inline-flex; align-items: center; gap: 5px; padding: 4px 9px; border-radius: 5px; background: #eff6ff; color: #1d4ed8; font: 700 13px var(--font-mono); }

.sim-canvas-wrap { position: relative; flex: 1; min-height: 280px; background: #071525; }
.canvas-legend { position: absolute; left: 10px; right: 10px; bottom: 10px; display: flex; flex-wrap: wrap; align-items: center; gap: 11px; padding: 6px 11px; border-radius: 6px; background: rgba(7, 21, 37, 0.84); border: 1px solid rgba(148, 163, 184, 0.22); color: #e2e8f0; font-size: 11px; pointer-events: none; }
.canvas-legend span { display: inline-flex; align-items: center; gap: 5px; }
.canvas-legend i { width: 8px; height: 8px; border-radius: 2px; }
.coord-text { margin-left: auto; font-family: var(--font-mono); color: #94a3b8; }

.sim-playback { min-height: 46px; display: flex; align-items: center; gap: 8px; padding: 0 12px; border-top: 1px solid var(--color-border); background: #f8fafc; }
.ctrl-btn { width: 32px; height: 32px; display: grid; place-items: center; border: 1px solid var(--color-border); border-radius: 5px; background: #fff; color: #1e293b; cursor: pointer; }
.scrub-slider { flex: 1; accent-color: #0f766e; cursor: pointer; }
.progress-pct { min-width: 36px; text-align: right; color: #334155; font: 600 11px var(--font-mono); }
.speed-select { height: 30px; padding: 0 8px; border: 1px solid var(--color-border); border-radius: 5px; background: #fff; color: #334155; font: 600 11px var(--font-mono); }

.kpi-strip { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.kpi-box { padding: 9px 10px; border: 1px solid var(--color-border); border-radius: var(--radius); background: #fff; }
.kpi-box span { display: flex; align-items: center; gap: 4px; color: #475569; font-size: 11px; }
.kpi-box b { display: block; margin-top: 4px; font: 700 17px var(--font-mono); color: #0f172a; }
.kpi-box small { font-size: 11px; font-weight: 500; color: #64748b; margin-left: 2px; }
.kpi-box.teal span { color: #0f766e; }
.kpi-box.amber span { color: #b45309; }
.kpi-box.red span { color: #b91c1c; }

.fire-growth-card, .exit-breakdown-card, .event-feed-card { padding-bottom: 10px; }
.fire-stats-row { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; padding: 8px 12px 4px; }
.fire-stats-row small { display: block; color: #64748b; font-size: 10px; }
.fire-stats-row b { color: #0f172a; font: 700 12px var(--font-mono); }
.hrr-spark { display: block; width: calc(100% - 24px); height: 56px; margin: 4px 12px 0; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 5px; }

.exit-bars { display: flex; flex-direction: column; gap: 7px; padding: 8px 12px 0; }
.exit-bar-row { display: grid; grid-template-columns: 82px 1fr 40px; align-items: center; gap: 8px; font-size: 11px; }
.exit-bar-row b { display: block; color: #0f172a; font-family: var(--font-mono); }
.exit-bar-row small { display: block; color: #64748b; font-size: 10px; }
.exit-bar-row em { text-align: right; color: #0f766e; font: 600 11px var(--font-mono); }
.bar-track { height: 7px; border-radius: 4px; background: #e2e8f0; overflow: hidden; }
.bar-track i { display: block; height: 100%; background: #10b981; border-radius: 4px; }
.bar-track i.window { background: #ea580c; }
.bar-track i.blocked { background: #ef4444; }

.event-feed-card { flex: 1; min-height: 120px; display: flex; flex-direction: column; }
.feed-list { flex: 1; overflow-y: auto; padding: 6px 12px 0; display: flex; flex-direction: column; gap: 7px; }
.feed-item { display: flex; gap: 8px; padding: 7px 9px; border-radius: 6px; border-left: 3px solid #38bdf8; background: #f8fafc; }
.feed-item.fire, .feed-item.warn, .feed-item.burn_through { border-left-color: #ef4444; background: #fef2f2; }
.feed-item.block, .feed-item.door_burn { border-left-color: #f59e0b; background: #fffbeb; }
.feed-item.window, .feed-item.combustible { border-left-color: #ea580c; background: #fff7ed; }
.feed-item.reroute { border-left-color: #2563eb; background: #eff6ff; }
.feed-item.done { border-left-color: #10b981; background: #ecfdf5; }

.quick-tag-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; padding: 5px 12px; border-bottom: 1px solid var(--color-border); background: #f8fafc; font-size: 11px; color: #475569; }
.quick-tag-bar button { display: inline-flex; align-items: center; gap: 4px; height: 22px; padding: 0 7px; border: 1px solid var(--color-border); border-radius: 4px; background: #fff; color: #334155; font-size: 10px; cursor: pointer; }
.quick-tag-bar button.active { border-color: #ea580c; background: #fff7ed; color: #c2410c; font-weight: 600; }
.quick-tag-bar i { width: 7px; height: 7px; border-radius: 2px; display: inline-block; }
.clear-zones-btn { margin-left: auto; color: #b91c1c !important; border-color: #fecaca !important; }
.agent-tracker-pill { position: absolute; top: 10px; left: 10px; display: inline-flex; align-items: center; gap: 9px; padding: 5px 10px; border-radius: 6px; background: rgba(15, 23, 42, 0.88); border: 1px solid rgba(250, 204, 21, 0.5); color: #f8fafc; font-size: 11px; }
.agent-tracker-pill b { color: #facc15; font-family: var(--font-mono); }
.agent-tracker-pill button { border: 0; background: transparent; color: #94a3b8; cursor: pointer; font-size: 14px; line-height: 1; }
.ab-compare-card { padding: 8px 11px; }
.ab-head { display: flex; align-items: center; justify-content: space-between; font-size: 11px; font-weight: 600; color: #0f172a; }
.ab-head span { display: inline-flex; align-items: center; gap: 5px; }
.ab-deltas { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin-top: 7px; }
.ab-deltas > div { padding: 5px 6px; border-radius: 5px; background: #f8fafc; border: 1px solid #e2e8f0; }
.ab-deltas small { display: block; font-size: 10px; color: #64748b; }
.ab-deltas b { display: block; font: 700 12px var(--font-mono); color: #0f172a; margin-top: 2px; }
.ab-deltas em { font: 600 10px var(--font-mono); color: #dc2626; }
.ab-deltas em.good { color: #059669; }
.ab-hint { margin: 5px 0 0; font-size: 10px; color: #64748b; line-height: 1.45; }
.ev-time { color: #475569; font: 600 11px var(--font-mono); white-space: nowrap; }
.feed-item b { display: block; color: #0f172a; font-size: 11px; }
.feed-item p { margin: 2px 0 0; color: #475569; font-size: 11px; line-height: 1.4; }
.empty-sub { display: flex; align-items: center; gap: 7px; padding: 12px; color: #64748b; font-size: 11px; line-height: 1.5; }

@media (max-width: 1280px) {
  .simulation-view { height: auto; }
  .sim-workbench { grid-template-columns: 260px minmax(0, 1fr); }
  .sim-center-stage { min-height: 540px; }
  .sim-right-col { grid-column: 1 / -1; display: grid; grid-template-columns: repeat(3, 1fr); }
}
@media (max-width: 820px) {
  .sim-workbench, .sim-right-col { grid-template-columns: 1fr; }
}
</style>

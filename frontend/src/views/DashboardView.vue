<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  Activity,
  ArrowRight,
  Ban,
  Box,
  Building2,
  CheckCircle2,
  Clock3,
  Database,
  DoorOpen,
  FileChartColumn,
  Flame,
  Layers,
  MapPinned,
  RadioTower,
  ScanLine,
  Server,
  ShieldCheck,
  UploadCloud,
  Wind,
} from 'lucide-vue-next'
import PlanCanvas from '../components/PlanCanvas.vue'
import SectionTitle from '../components/SectionTitle.vue'
import { API_BASE_URL } from '../services/api-base'
import { listBuildings, type BuildingRecord } from '../services/building-api'
import { cloudBuildingId, importedBuildingModel, importedFileName } from '../stores/cad-import'
import { latestSimulationMode, latestSimulationResult, latestSimulationTimestamp } from '../stores/simulation-result'
import { isSemanticModelV2 } from '../types/building-model'

interface HealthSnapshot {
  status: string
  database: string
  storage: string
}

const model = computed(() => importedBuildingModel.value)
const semantic = computed(() => (isSemanticModelV2(model.value?.semantic) ? model.value!.semantic! : null))
const plan = computed(() => semantic.value?.plan ?? null)
const hasPlan = computed(() => Boolean(plan.value && plan.value.walls.length))
const sim = computed(() => latestSimulationResult.value)

const now = ref(new Date())
let clockTimer = 0
const cloudBuildings = ref<BuildingRecord[]>([])
const cloudLoading = ref(false)
const health = ref<HealthSnapshot | null>(null)

async function fetchBackendOverview() {
  cloudLoading.value = true
  try {
    const [healthRes, buildings] = await Promise.allSettled([
      fetch(`${API_BASE_URL}/health`).then((r) => (r.ok ? r.json() : null)),
      listBuildings(0, 12),
    ])
    if (healthRes.status === 'fulfilled' && healthRes.value) {
      health.value = {
        status: healthRes.value.status ?? 'ok',
        database: healthRes.value.database?.status ?? 'unknown',
        storage: healthRes.value.object_storage?.status ?? 'unknown',
      }
    } else {
      health.value = null
    }
    if (buildings.status === 'fulfilled') {
      cloudBuildings.value = buildings.value
    }
  } finally {
    cloudLoading.value = false
  }
}

onMounted(() => {
  clockTimer = window.setInterval(() => { now.value = new Date() }, 1000)
  void fetchBackendOverview()
})

onBeforeUnmount(() => {
  window.clearInterval(clockTimer)
})

const buildingTitle = computed(() => (
  model.value ? (importedFileName.value || model.value.source.fileName).replace(/\.[^.]+$/, '') : '尚未导入建筑图纸'
))

const floorLabel = computed(() => {
  if (!plan.value) return '--'
  const lv = plan.value.floorLevel ?? 1
  return lv === 1 ? '首层 1F' : lv === 2 ? '二层 2F' : `${lv}层+`
})

const scaleText = computed(() => {
  const s = semantic.value?.source.scaleToMeters
  return s !== undefined ? `1u = ${Number(s.toFixed(4))}m` : '--'
})

const netAreaText = computed(() => {
  if (!plan.value?.rooms.length) return '--'
  const sum = plan.value.rooms.reduce((acc, r) => acc + Math.max(0, r.area ?? 0), 0)
  return `${sum.toFixed(1)} m²`
})

const wallCount = computed(() => plan.value?.walls.length ?? model.value?.stats.walls ?? 0)
const roomCount = computed(() => plan.value?.rooms.length ?? 0)
const doors = computed(() => plan.value?.doors ?? [])
const windows = computed(() => plan.value?.windows ?? [])
const stairs = computed(() => plan.value?.stairs ?? [])
const elevators = computed(() => plan.value?.elevators ?? [])

const activeExits = computed(() => doors.value.filter((d) => !d.disabled && d.status !== 'disabled' && d.isExit))
const disabledDoors = computed(() => doors.value.filter((d) => d.disabled || d.status === 'disabled'))
const reviewedDoors = computed(() => doors.value.filter((d) => d.status !== 'auto'))
const pendingDoorCount = computed(() => Math.max(0, doors.value.length - reviewedDoors.value.length))
const auditPercent = computed(() => (doors.value.length ? Math.round((reviewedDoors.value.length / doors.value.length) * 100) : 0))
const escapableWindows = computed(() => windows.value.filter((w) => w.usableForEscape))

const pipelineSteps = computed(() => [
  {
    code: '01',
    title: '图纸解析',
    to: '/blueprint',
    icon: MapPinned,
    state: model.value ? 'done' : 'active',
    detail: model.value ? `${wallCount.value} 墙段 · ${doors.value.length} 门` : '上传 DXF / PDF',
  },
  {
    code: '02',
    title: '二维审核',
    to: '/plan',
    icon: ScanLine,
    state: !hasPlan.value ? 'pending' : pendingDoorCount.value === 0 ? 'done' : 'active',
    detail: hasPlan.value ? `已核 ${reviewedDoors.value.length}/${doors.value.length}` : '待解析平面',
  },
  {
    code: '03',
    title: '三维建模',
    to: '/building',
    icon: Box,
    state: model.value ? 'done' : 'pending',
    detail: model.value ? `${roomCount.value} 房间 · 3D 就绪` : '等待图纸',
  },
  {
    code: '04',
    title: '三维演练',
    to: '/simulation-3d',
    icon: RadioTower,
    state: sim.value && latestSimulationMode.value === '3d' ? 'done' : hasPlan.value ? 'active' : 'pending',
    detail: sim.value && latestSimulationMode.value === '3d' ? `${sim.value.evacuationRate}% 撤离` : '立体火烟演练',
  },
  {
    code: '05',
    title: '二维推演',
    to: '/simulation',
    icon: RadioTower,
    state: sim.value ? 'done' : hasPlan.value ? 'active' : 'pending',
    detail: sim.value ? `${sim.value.evacuationRate}% 撤离` : '平面势场推演',
  },
  {
    code: '06',
    title: '评估报告',
    to: '/report',
    icon: FileChartColumn,
    state: sim.value ? 'done' : 'pending',
    detail: sim.value ? `评分 ${sim.value.score.toFixed(1)}` : '推演后生成',
  },
])

const simDurationText = computed(() => {
  if (!sim.value) return '--:--'
  const s = Math.round(sim.value.durationSeconds)
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
})
</script>

<template>
  <div class="page-content overview-shell">
    <!-- 顶部工程态势头 -->
    <header class="panel overview-header">
      <div class="header-main">
        <div class="header-badge">
          <Building2 :size="18" />
        </div>
        <div>
          <div class="header-eyebrow">
            <span>FIRESAFE WORKSPACE</span>
            <i class="dot" :class="health ? 'online' : 'offline'"></i>
            <span class="service-text" role="status" aria-atomic="true">
              {{ health ? `后端在线 · DB ${health.database === 'ok' ? '正常' : health.database}` : '本地离线模式（支持本地解析）' }}
            </span>
          </div>
          <div class="header-title-row">
            <h2>{{ buildingTitle }}</h2>
            <div v-if="hasPlan" class="meta-chips">
              <span>{{ floorLabel }}</span>
              <span>净面积 {{ netAreaText }}</span>
              <span>比例 {{ scaleText }}</span>
            </div>
          </div>
        </div>
      </div>

      <div class="header-actions">
        <div class="clock-box">
          <b>{{ now.toLocaleTimeString('zh-CN', { hour12: false }) }}</b>
          <small>{{ now.toLocaleDateString('zh-CN') }}</small>
        </div>
        <RouterLink to="/blueprint" class="btn-outline">
          <UploadCloud :size="15" />上传/更换图纸
        </RouterLink>
        <RouterLink :to="hasPlan ? '/simulation-3d' : '/blueprint'" class="primary-button">
          {{ hasPlan ? '启动三维疏散演练' : '开始解析图纸' }} <ArrowRight :size="16" />
        </RouterLink>
      </div>
    </header>

    <!-- 5 阶段流水线进度条 -->
    <nav class="pipeline-strip" aria-label="消防推演全流程">
      <RouterLink
        v-for="step in pipelineSteps"
        :key="step.code"
        :to="step.to"
        class="panel step-card"
        :class="step.state"
      >
        <div class="step-top">
          <span class="step-code">{{ step.code }}</span>
          <component :is="step.icon" :size="16" />
          <span class="step-state">
            {{ step.state === 'done' ? '就绪' : step.state === 'active' ? '当前' : '未开始' }}
          </span>
        </div>
        <b>{{ step.title }}</b>
        <small>{{ step.detail }}</small>
      </RouterLink>
    </nav>

    <!-- 三栏核心工程看板 -->
    <div class="overview-grid">
      <!-- 左栏：建筑构件指标 + 审核进度 + 云端档案 -->
      <aside class="col-left">
        <section class="panel card-block">
          <SectionTitle title="建筑结构要素" :subtitle="hasPlan ? '来自当前二维平面图统计' : '等待导入图纸'" />
          <div class="stat-matrix">
            <div class="stat-cell">
              <span>语义墙段</span>
              <b>{{ wallCount }}</b>
              <small>段墙体</small>
            </div>
            <div class="stat-cell">
              <span>封闭房间</span>
              <b>{{ roomCount }}</b>
              <small>个空间</small>
            </div>
            <div class="stat-cell">
              <span>门 / 出口</span>
              <b>{{ doors.length }}<em v-if="activeExits.length">/{{ activeExits.length }}出口</em></b>
              <small>{{ disabledDoors.length ? `停用 ${disabledDoors.length}` : '全部启用' }}</small>
            </div>
            <div class="stat-cell">
              <span>窗户 / 破窗</span>
              <b>{{ windows.length }}<em v-if="escapableWindows.length">/{{ escapableWindows.length }}破窗</em></b>
              <small>外墙采光/逃生</small>
            </div>
          </div>

          <div class="audit-bar-box">
            <div class="audit-bar-head">
              <span>二维门与出口审核完成度</span>
              <b>{{ reviewedDoors.length }} / {{ doors.length }} ({{ auditPercent }}%)</b>
            </div>
            <div class="progress-rail"><i :style="{ width: `${auditPercent}%` }"></i></div>
          </div>
        </section>

        <section class="panel card-block archive-card">
          <SectionTitle title="数据库建档记录" :subtitle="cloudBuildings.length ? `共 ${cloudBuildings.length} 份档案` : 'MySQL + MinIO'" >
            <Database :size="15" />
          </SectionTitle>
          <div v-if="cloudBuildings.length" class="archive-list">
            <div
              v-for="item in cloudBuildings"
              :key="item.id"
              class="archive-row"
              :class="{ current: item.id === cloudBuildingId }"
            >
              <div>
                <b>{{ item.name }}</b>
                <small>{{ item.dxf_filename }}</small>
              </div>
              <span class="archive-tag">{{ item.id === cloudBuildingId ? '当前' : `#${item.id}` }}</span>
            </div>
          </div>
          <div v-else class="archive-empty">
            <Server :size="16" />
            <span>{{ cloudLoading ? '正在读取云端建筑目录…' : '暂无云端建筑记录，上传 DXF 后将自动归档至数据库' }}</span>
          </div>
        </section>
      </aside>

      <!-- 中栏：实时 2D 平面图主视窗 -->
      <section class="panel col-center">
        <SectionTitle
          :title="hasPlan ? `${buildingTitle} · 2D 结构与出口总览` : '2D 平面工作视窗'"
          :subtitle="hasPlan ? '绿色为可用疏散出口，橙色为可破窗外窗，黄色为电梯禁行区' : '导入 DXF 图纸后可在此预览空间拓扑与出口分布'"
          :tag="hasPlan ? '2D PLAN' : 'EMPTY'"
        >
          <div class="center-links">
            <RouterLink v-if="hasPlan" to="/plan" class="mini-link">去审核门窗 <ArrowRight :size="13" /></RouterLink>
            <RouterLink v-if="model" to="/building" class="mini-link secondary">3D 模型</RouterLink>
          </div>
        </SectionTitle>

        <div v-if="hasPlan" class="plan-preview-stage">
          <PlanCanvas
            :model="model"
            show-walls
            show-rooms
            show-doors
            show-windows
            show-elevators
            show-stairs
            :show-raw="false"
            :show-openings="false"
          />
        </div>
        <div v-else class="plan-empty-stage">
          <UploadCloud :size="40" />
          <b>尚未加载建筑平面数据</b>
          <p>请前往「AI 图纸解析」上传天正/CAD 的 DXF 图纸，系统会自动识别墙体、房间、楼梯、电梯与逃生出口。</p>
          <RouterLink to="/blueprint" class="primary-button">上传 DXF 图纸 <ArrowRight :size="16" /></RouterLink>
        </div>

        <div class="stage-footer">
          <div class="legend-inline">
            <span><i style="background:#059669" />楼梯/安全出口 ({{ activeExits.length }})</span>
            <span><i style="background:#f59e0b" />房间门</span>
            <span><i style="background:#ea580c" />破窗逃生 ({{ escapableWindows.length }})</span>
            <span><i style="background:#38bdf8" />普通窗</span>
            <span><i style="background:#94a3b8" />停用门 ({{ disabledDoors.length }})</span>
          </div>
        </div>
      </section>

      <!-- 右栏：疏散关键节点 + 最新 2D 推演结论 -->
      <aside class="col-right">
        <section class="panel card-block">
          <SectionTitle title="疏散关键节点" subtitle="物理隔离与可用出口核查" />
          <div class="facility-list">
            <div class="facility-item good">
              <DoorOpen :size="15" />
              <div>
                <b>有效疏散出口</b>
                <small>{{ activeExits.length ? activeExits.map((d) => d.id).join(' · ') : '尚未设置有效出口' }}</small>
              </div>
              <span>{{ activeExits.length }} 处</span>
            </div>
            <div class="facility-item good">
              <Layers :size="15" />
              <div>
                <b>疏散楼梯间</b>
                <small>{{ stairs.length ? `${stairs.length} 部可用逃生楼梯` : '未检测到楼梯构件' }}</small>
              </div>
              <span>{{ stairs.length }} 部</span>
            </div>
            <div class="facility-item warn">
              <Wind :size="15" />
              <div>
                <b>应急破窗逃生口</b>
                <small>{{ escapableWindows.length ? escapableWindows.map((w) => w.id).join(' · ') : '未启用外窗破窗备用' }}</small>
              </div>
              <span>{{ escapableWindows.length }} 扇</span>
            </div>
            <div class="facility-item danger">
              <Ban :size="15" />
              <div>
                <b>火灾禁乘电梯井</b>
                <small>{{ elevators.length ? '寻路与模拟已强制设为禁行区' : '无电梯井构件' }}</small>
              </div>
              <span>{{ elevators.length }} 部</span>
            </div>
          </div>
        </section>

        <section class="panel card-block sim-summary-card">
          <SectionTitle :title="sim ? `最近${latestSimulationMode === '3d' ? '三维' : '二维'}疏散演练结论` : '最近疏散演练结论'" :subtitle="sim ? `${latestSimulationTimestamp} · ${sim.intensity}火势` : '尚未运行推演'">
            <Flame v-if="sim" :size="16" style="color:#ef4444" />
          </SectionTitle>

          <template v-if="sim">
            <div class="sim-kpis">
              <div class="sim-kpi">
                <span>综合评分</span>
                <b>{{ sim.score.toFixed(1) }}</b>
              </div>
              <div class="sim-kpi">
                <span>安全撤离</span>
                <b>{{ sim.evacuatedTotal }}/{{ sim.totalPeople }}</b>
              </div>
              <div class="sim-kpi">
                <span>总耗时</span>
                <b>{{ simDurationText }}</b>
              </div>
            </div>
            <div class="sim-detail-line">
              <Activity :size="14" />
              <span>起火区：<b>{{ sim.fireOrigin.roomLabel }}</b> · 峰值功率 <b>{{ Math.round(sim.peakHrrKw) }} kW</b></span>
            </div>
            <div v-if="sim.exitBreakdown.length" class="sim-exit-chips">
              <span v-for="e in sim.exitBreakdown.slice(0, 4)" :key="e.id" :class="{ window: e.kind === 'breakable_window' }">
                {{ e.id }}: {{ e.count }}人
              </span>
            </div>
            <RouterLink to="/report" class="primary-button full-btn">
              查看完整评估报告 <ShieldCheck :size="15" />
            </RouterLink>
          </template>

          <div v-else class="sim-pending-box">
            <Clock3 :size="20" />
            <div>
              <b>等待首次三维/二维火灾疏散模拟</b>
              <p>{{ hasPlan ? '平面图已就绪，点击下方按钮可进入三维建筑设置起火点并生成真实撤离耗时与出口分流结果。' : '导入并核对图纸后即可运行疏散模拟。' }}</p>
            </div>
            <RouterLink :to="hasPlan ? '/simulation-3d' : '/blueprint'" class="btn-outline full-btn">
              {{ hasPlan ? '前往三维模拟演练' : '先上传图纸' }} <ArrowRight :size="14" />
            </RouterLink>
          </div>
        </section>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.overview-shell {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: calc(100dvh - 116px);
}

.overview-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
}
.header-main { display: flex; align-items: center; gap: 12px; min-width: 0; }
.header-badge { width: 42px; height: 42px; display: grid; place-items: center; border-radius: 8px; background: #eff6ff; color: #2563eb; flex-shrink: 0; }
.header-eyebrow { display: flex; align-items: center; gap: 7px; font-size: 10px; font-weight: 600; letter-spacing: .05em; color: #64748b; }
.dot { width: 7px; height: 7px; border-radius: 50%; background: #94a3b8; }
.dot.online { background: #10b981; }
.dot.offline { background: #f59e0b; }
.service-text { letter-spacing: normal; font-weight: 500; color: #475569; }
.header-title-row { display: flex; flex-wrap: wrap; align-items: baseline; gap: 10px; margin-top: 2px; }
.header-title-row h2 { margin: 0; color: #0f172a; font-size: clamp(17px, 1.35vw, 21px); line-height: 1.25; }
.meta-chips { display: inline-flex; flex-wrap: wrap; gap: 6px; }
.meta-chips span { padding: 2px 7px; border: 1px solid #dbeafe; border-radius: 4px; background: #f8fbff; color: #1e40af; font: 500 11px var(--font-mono); }

.header-actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.clock-box { display: flex; flex-direction: column; align-items: flex-end; padding-right: 10px; border-right: 1px solid var(--color-border); }
.clock-box b { color: #0f172a; font: 700 14px var(--font-mono); line-height: 1.1; }
.clock-box small { color: #64748b; font-size: 10px; margin-top: 2px; }
.btn-outline { min-height: 38px; display: inline-flex; align-items: center; justify-content: center; gap: 6px; padding: 0 13px; border: 1px solid var(--color-border-strong); border-radius: 6px; background: #fff; color: #334155; font-size: 12px; font-weight: 600; cursor: pointer; transition: background .14s, border-color .14s; }
.btn-outline:hover { background: #f8fafc; border-color: #94a3b8; }
.header-actions .primary-button { min-height: 38px; }

/* 6 步流程条 */
.pipeline-strip { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 10px; }
.step-card { padding: 10px 12px; display: flex; flex-direction: column; gap: 3px; cursor: pointer; transition: border-color .15s, transform .15s; border-left: 3px solid #cbd5e1; }
.step-card:hover { border-color: #93c5fd; transform: translateY(-1px); }
.step-card.done { border-left-color: #10b981; }
.step-card.active { border-left-color: #2563eb; background: #f8fbff; }
.step-top { display: flex; align-items: center; gap: 6px; color: #64748b; }
.step-code { font: 700 11px var(--font-mono); color: #2563eb; }
.step-state { margin-left: auto; padding: 1px 6px; border-radius: 4px; font-size: 10px; font-weight: 600; background: #f1f5f9; color: #64748b; }
.step-card.done .step-state { background: #dcfce7; color: #065f46; }
.step-card.active .step-state { background: #dbeafe; color: #1d4ed8; }
.step-card b { color: #0f172a; font-size: 12px; margin-top: 2px; }
.step-card small { color: #64748b; font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

/* 三栏主力看板 */
.overview-grid {
  flex: 1;
  min-height: 440px;
  display: grid;
  grid-template-columns: clamp(250px, 20vw, 310px) minmax(0, 1fr) clamp(260px, 21vw, 320px);
  gap: 12px;
  align-items: stretch;
}
.col-left, .col-right { display: flex; flex-direction: column; gap: 10px; min-height: 0; }
.card-block { display: flex; flex-direction: column; padding-bottom: 12px; }

.stat-matrix { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; padding: 10px 12px 6px; }
.stat-cell { padding: 8px 10px; border: 1px solid #edf2f7; border-radius: 6px; background: #f8fafc; }
.stat-cell span { display: block; color: #64748b; font-size: 11px; }
.stat-cell b { display: block; margin-top: 3px; color: #0f172a; font: 700 17px var(--font-mono); }
.stat-cell em { margin-left: 4px; font-size: 10px; font-style: normal; font-weight: 600; color: #059669; }
.stat-cell small { display: block; margin-top: 2px; color: #64748b; font-size: 10px; }

.audit-bar-box { padding: 6px 12px 0; }
.audit-bar-head { display: flex; justify-content: space-between; font-size: 11px; color: #475569; margin-bottom: 5px; }
.audit-bar-head b { color: #1d4ed8; font-family: var(--font-mono); }
.progress-rail { height: 6px; border-radius: 3px; background: #e2e8f0; overflow: hidden; }
.progress-rail i { display: block; height: 100%; background: linear-gradient(90deg, #2563eb, #10b981); transition: width .2s; }

.archive-card { flex: 1; min-height: 140px; overflow: hidden; }
.archive-list { flex: 1; overflow-y: auto; padding: 8px 12px 0; display: flex; flex-direction: column; gap: 6px; max-height: 210px; }
.archive-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 7px 9px; border: 1px solid #edf2f7; border-radius: 6px; background: #fff; }
.archive-row.current { border-color: #93c5fd; background: #eff6ff; }
.archive-row b { display: block; color: #0f172a; font-size: 11px; }
.archive-row small { display: block; color: #64748b; font-size: 10px; }
.archive-tag { padding: 2px 6px; border-radius: 4px; background: #f1f5f9; color: #475569; font: 600 10px var(--font-mono); }
.archive-row.current .archive-tag { background: #2563eb; color: #fff; }
.archive-empty { display: flex; align-items: center; gap: 8px; padding: 14px 12px; color: #64748b; font-size: 11px; line-height: 1.5; }

.col-center { display: flex; flex-direction: column; min-height: 360px; overflow: hidden; }
.center-links { display: flex; align-items: center; gap: 6px; }
.mini-link { display: inline-flex; align-items: center; gap: 4px; padding: 5px 10px; border-radius: 5px; background: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe; font-size: 11px; font-weight: 600; }
.mini-link:hover { background: #dbeafe; }
.mini-link.secondary { background: #fff; color: #475569; border-color: var(--color-border); }
.plan-preview-stage { flex: 1; min-height: 300px; border-top: 1px solid var(--color-border); background: #fff; }
.plan-empty-stage { flex: 1; min-height: 300px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; padding: 24px; border-top: 1px solid var(--color-border); background: #f8fafc; color: #64748b; text-align: center; }
.plan-empty-stage svg { color: #2563eb; }
.plan-empty-stage b { color: #0f172a; font-size: 14px; }
.plan-empty-stage p { margin: 0; max-width: 380px; font-size: 12px; line-height: 1.6; }

.stage-footer { padding: 8px 14px; border-top: 1px solid var(--color-border); background: #f8fafc; }
.legend-inline { display: flex; flex-wrap: wrap; gap: 14px; font-size: 11px; color: #475569; }
.legend-inline span { display: inline-flex; align-items: center; gap: 5px; }
.legend-inline i { width: 10px; height: 7px; border-radius: 2px; display: inline-block; }

.facility-list { padding: 8px 12px 0; display: flex; flex-direction: column; gap: 7px; }
.facility-item { display: flex; align-items: center; gap: 9px; padding: 7px 9px; border-radius: 6px; border: 1px solid #edf2f7; background: #f8fafc; }
.facility-item svg { flex-shrink: 0; color: #475569; }
.facility-item.good svg { color: #059669; }
.facility-item.warn svg { color: #ea580c; }
.facility-item.danger svg { color: #dc2626; }
.facility-item > div { flex: 1; min-width: 0; }
.facility-item b { display: block; color: #0f172a; font-size: 11px; }
.facility-item small { display: block; color: #64748b; font-size: 10px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.facility-item > span { font: 700 11px var(--font-mono); color: #334155; white-space: nowrap; }

.sim-summary-card { flex: 1; }
.sim-kpis { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; padding: 10px 12px 6px; }
.sim-kpi { padding: 7px 8px; border-radius: 6px; background: #f8fafc; border: 1px solid #edf2f7; text-align: center; }
.sim-kpi span { display: block; color: #64748b; font-size: 10px; }
.sim-kpi b { display: block; margin-top: 2px; color: #0f172a; font: 700 14px var(--font-mono); }
.sim-detail-line { display: flex; align-items: center; gap: 6px; margin: 4px 12px; color: #475569; font-size: 11px; }
.sim-detail-line b { color: #0f172a; }
.sim-exit-chips { display: flex; flex-wrap: wrap; gap: 5px; margin: 6px 12px 10px; }
.sim-exit-chips span { padding: 2px 7px; border-radius: 4px; background: #ecfdf5; border: 1px solid #a7f3d0; color: #065f46; font: 600 10px var(--font-mono); }
.sim-exit-chips span.window { background: #fff7ed; border-color: #fed7aa; color: #c2410c; }
.full-btn { width: calc(100% - 24px); margin: 4px 12px 0; min-height: 34px; font-size: 12px; }

.sim-pending-box { display: flex; flex-direction: column; gap: 8px; padding: 12px; color: #64748b; font-size: 11px; }
.sim-pending-box svg { color: #2563eb; }
.sim-pending-box b { display: block; color: #0f172a; font-size: 12px; }
.sim-pending-box p { margin: 2px 0 0; line-height: 1.5; }
.sim-pending-box .full-btn { width: 100%; margin: 4px 0 0; }

@media (max-width: 1320px) {
  .overview-grid { grid-template-columns: 260px minmax(0, 1fr); }
  .col-right { grid-column: 1 / -1; display: grid; grid-template-columns: 1fr 1fr; }
}
@media (max-width: 960px) {
  .pipeline-strip { grid-template-columns: repeat(2, 1fr); }
  .overview-grid, .col-right { grid-template-columns: 1fr; }
}
</style>

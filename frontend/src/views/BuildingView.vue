<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ArrowRight, Box, Building2, Eye, Layers3, Maximize2, MousePointer2, Rotate3D, Route, ScanLine } from 'lucide-vue-next'
import SectionTitle from '../components/SectionTitle.vue'
import StepNav from '../components/StepNav.vue'
import ThreeBuilding from '../components/ThreeBuilding.vue'
import { importedBuildingModel, importedFileName } from '../stores/cad-import'
import { isSemanticModelV2 } from '../types/building-model'

const floor = ref(0)
const exploded = ref(false)
const showRoute = ref(true)
const showGrid = ref(true)
const viewerRef = ref<InstanceType<typeof ThreeBuilding>>()
const stageRef = ref<HTMLElement>()

const model = computed(() => importedBuildingModel.value)
const semantic = computed(() => model.value?.semantic ?? null)
const semanticV2 = computed(() => (isSemanticModelV2(semantic.value) ? semantic.value : null))
const floorNames = computed(() => model.value ? ['整层建筑', '一层'] : ['整栋建筑', '一层', '二层', '三层'])
const modelTitle = computed(() => model.value ? importedFileName.value.replace(/\.[^.]+$/, '') : '教学楼三维模型')
const vectorCount = computed(() => model.value?.stats.segments ?? 46)
const semanticWallCount = computed(() => model.value?.semantic?.metadata.wallCenterlines ?? 0)
const semanticDoorCount = computed(() => model.value?.semantic?.metadata.doorCount ?? 0)
const semanticWindowCount = computed(() => model.value?.semantic?.metadata.windowCount ?? 0)
const semanticElevatorCount = computed(() => model.value?.semantic?.metadata.elevatorCount ?? 0)
const semanticStairCount = computed(() => model.value?.semantic?.metadata.stairCount ?? 0)
const semanticRoomCount = computed(() => model.value?.semantic?.metadata.roomCount ?? 0)
const floorCount = computed(() => semanticV2.value?.floors.length ?? 0)
const scaleSourceLabel = computed(() => {
  const source = semantic.value?.source.scaleSource
  if (source === 'manual') return '手动校准'
  if (source === 'units') return '图纸单位'
  if (source === 'inferred') return '自动推断'
  return '默认 1:1'
})
const scaleText = computed(() => {
  const value = semantic.value?.source.scaleToMeters
  if (value === undefined) return ''
  return `1u = ${Number(value.toFixed(4))} m`
})

const resetView = () => viewerRef.value?.resetView()
const toggleFullscreen = () => {
  const element = stageRef.value
  if (!element) return
  if (document.fullscreenElement) void document.exitFullscreen()
  else void element.requestFullscreen().catch(() => undefined)
}

const generating = ref(false)
const genProgress = ref(0)
let genTimer = 0
const genStage = computed(() => (
  genProgress.value < 40 ? '解析墙体与房间语义…'
    : genProgress.value < 75 ? '构建楼板与楼层网格…'
      : '同步消防设施与出口…'
))
onMounted(() => {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  generating.value = true
  const start = performance.now()
  genTimer = window.setInterval(() => {
    genProgress.value = Math.min(100, Math.round((performance.now() - start) / 14))
    if (genProgress.value >= 100) {
      window.clearInterval(genTimer)
      window.setTimeout(() => { generating.value = false }, 400)
    }
  }, 70)
})
onBeforeUnmount(() => window.clearInterval(genTimer))
</script>

<template>
  <div class="page-content building-view">
    <div class="page-heading">
      <div>
        <StepNav />
        <h2>三维建筑自动生成</h2>
        <p>{{ model?.semantic ? `已识别 ${semanticWallCount} 组墙体、${semanticRoomCount} 个房间与 ${floorCount} 块地面，按真实米制生成可交互建筑模型。` : model ? '根据上传图纸的矢量线段生成轻量三维预览；启动后端后可自动进行墙体语义识别。' : '根据内置图纸解析结果生成可旋转、可分层查看的教学楼三维模型。' }}</p>
      </div>
    </div>
    <div class="building-layout">
      <section class="panel model-panel">
        <SectionTitle :title="modelTitle" subtitle="可拖拽旋转 · 滚轮缩放 · 视角按建筑尺寸自适应" :tag="model ? '上传数据' : '演示模型'">
          <div class="viewer-tools">
            <button aria-label="重置视角" title="重置视角" @click="resetView"><Rotate3D :size="16" /></button>
            <button aria-label="全屏查看" title="全屏查看" @click="toggleFullscreen"><Maximize2 :size="16" /></button>
            <button aria-label="显示参考网格" title="显示参考网格" :aria-pressed="showGrid" :class="{ active: showGrid }" @click="showGrid = !showGrid"><Eye :size="16" /></button>
          </div>
        </SectionTitle>
        <div ref="stageRef" class="model-stage">
          <ThreeBuilding ref="viewerRef" :floor="floor" :exploded="exploded" :show-route="showRoute" :show-grid="showGrid" :model="model" />
          <div class="model-hint"><MousePointer2 :size="15" /> 拖动模型自由查看建筑结构</div>
          <Transition name="gen-fade">
            <div v-if="generating" class="model-generating">
              <span class="visually-hidden" role="status">正在生成三维建筑模型</span>
              <div class="gen-card" aria-hidden="true">
                <div class="gen-icon"><Box :size="24" /></div>
                <b>正在生成三维建筑模型</b>
                <span>{{ genStage }}</span>
                <div class="gen-bar"><i :style="{ width: `${genProgress}%` }"></i></div>
                <strong>{{ genProgress }}%</strong>
              </div>
            </div>
          </Transition>
        </div>
        <div v-if="!model" class="floor-switch">
          <button v-for="(name, i) in floorNames" :key="name" :class="{ active: floor === i }" @click="floor = i">
            <span>{{ i === 0 ? 'ALL' : `F${i}` }}</span>{{ name }}
          </button>
        </div>
        <div v-else class="metric-strip">
          <span><i></i>真实米制</span>
          <span v-if="scaleText">比例 {{ scaleText }} · {{ scaleSourceLabel }}</span>
          <span>房间 {{ semanticRoomCount }} · 地面 {{ floorCount }}<template v-if="semanticElevatorCount"> · 电梯 {{ semanticElevatorCount }}</template><template v-if="semanticStairCount"> · 楼梯 {{ semanticStairCount }}</template></span>
        </div>
      </section>
      <aside class="building-sidebar">
        <section class="panel model-data">
          <SectionTitle title="模型数据" subtitle="实时计算参数" />
          <div class="data-cards">
            <div><Box /><span>语义墙体<b>{{ model?.semantic ? `${semanticWallCount} 组` : `${vectorCount} 个` }}</b></span></div>
            <div><Building2 /><span>门 / 窗构件<b>{{ model?.semantic ? `${semanticDoorCount} / ${semanticWindowCount}` : '3 层演示' }}</b></span></div>
            <div><ScanLine /><span>封闭房间<b>{{ semanticRoomCount }} 个</b></span></div>
            <div><Route /><span>地面 / 比例<b>{{ semantic ? `${floorCount} 块 · ${scaleText}` : '演示数据' }}</b></span></div>
          </div>
        </section>
        <section class="panel display-setting">
          <SectionTitle title="显示控制" />
          <template v-if="!model">
            <label><span><Layers3 :size="17" />楼层爆炸视图</span><input v-model="exploded" type="checkbox" /><i></i></label>
            <label><span><Route :size="17" />疏散路径网络</span><input v-model="showRoute" type="checkbox" /><i></i></label>
          </template>
          <label><span><Eye :size="17" />参考网格（1 米）</span><input v-model="showGrid" type="checkbox" /><i></i></label>
        </section>
        <section class="panel generated-note">
          <div>
            <span><Box :size="20" /></span>
            <div>
              <b>{{ model ? '上传图纸模型构建完成' : '演示模型构建完成' }}</b>
              <p>{{ model?.semantic ? `已按真实米制构建 ${semanticWallCount} 组墙体、${semanticDoorCount} 樘门、${semanticWindowCount} 扇窗${semanticElevatorCount ? `、${semanticElevatorCount} 部电梯井` : ''}${semanticStairCount ? `、${semanticStairCount} 部疏散楼梯` : ''}与 ${semanticRoomCount} 个房间，可直接进入推演配置。` : model ? `已将 ${vectorCount} 条图纸矢量线转换为 Three.js 空间构件（预览比例约 30 m 跨度），可继续配置火灾场景。` : '墙体、楼板、房间及消防设施已成功转换为三维空间对象，可直接进入推演。' }}</p>
            </div>
          </div>
          <RouterLink to="/simulation" class="primary-button">配置火灾推演 <ArrowRight :size="17" /></RouterLink>
        </section>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.viewer-tools button.active { border-color: #93c5fd; color: #1d4ed8; background: #eff6ff; }
.metric-strip { display: flex; flex-wrap: wrap; align-items: center; gap: 16px; padding: 10px 14px; border-top: 1px solid var(--color-border); background: #fff; color: #475569; font-size: 12px; }
.metric-strip i { display: inline-block; width: 7px; height: 7px; margin-right: 6px; border-radius: 50%; background: #059669; }
.model-generating { position: absolute; inset: 0; z-index: 4; display: grid; place-items: center; background: rgba(7, 25, 43, .55); backdrop-filter: blur(3px); }
.gen-card { width: 250px; display: flex; flex-direction: column; align-items: center; padding: 22px 24px; border: 1px solid #2d4960; border-radius: 10px; background: rgba(13, 33, 53, .92); box-shadow: 0 18px 40px rgba(3, 12, 24, .45); }
.gen-icon { position: relative; width: 46px; height: 46px; display: grid; place-items: center; color: #38bdf8; border-radius: 10px; background: #12324f; }
.gen-icon::after { content: ""; position: absolute; inset: -5px; border: 1px solid rgba(56, 189, 248, .45); border-radius: 13px; animation: gen-pulse 1.4s ease-out infinite; }
.gen-card b { margin-top: 12px; color: #f1f7fd; font-size: 12px; }
.gen-card span { margin-top: 4px; color: #8fa9c1; font-size: 11px; }
.gen-bar { width: 100%; height: 5px; margin-top: 14px; overflow: hidden; border-radius: 3px; background: rgba(255, 255, 255, .14); }
.gen-bar i { display: block; height: 100%; border-radius: 3px; background: linear-gradient(90deg, #38bdf8, #2563eb); transition: width .12s linear; }
.gen-card strong { margin-top: 8px; color: #7dd3fc; font: 12px var(--font-mono); }
.gen-fade-leave-active { transition: opacity .35s ease; }
.gen-fade-leave-to { opacity: 0; }
@keyframes gen-pulse { 0% { opacity: .9; transform: scale(.9); } 100% { opacity: 0; transform: scale(1.25); } }
</style>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowRight, Box, Building2, Eye, Layers3, Maximize2, MousePointer2, Rotate3D, Route, ScanLine } from 'lucide-vue-next'
import SectionTitle from '../components/SectionTitle.vue'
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
</script>

<template>
  <div class="page-content building-view">
    <div class="page-heading">
      <div>
        <span class="eyebrow"><i></i>步骤 2 / 4</span>
        <h2>三维建筑自动生成</h2>
        <p>{{ model?.semantic ? `已识别 ${semanticWallCount} 组墙体、${semanticRoomCount} 个房间与 ${floorCount} 块地面，按真实米制生成可交互建筑模型。` : model ? '根据上传图纸的矢量线段生成轻量三维预览；启动后端后可自动进行墙体语义识别。' : '根据内置图纸解析结果生成可旋转、可分层查看的教学楼三维模型。' }}</p>
      </div>
      <div class="step-chip">流程进度 <b>02</b><span>/ 04</span></div>
    </div>
    <div class="building-layout">
      <section class="panel model-panel">
        <SectionTitle :title="modelTitle" subtitle="可拖拽旋转 · 滚轮缩放 · 视角按建筑尺寸自适应" :tag="model ? '上传数据' : '演示模型'">
          <div class="viewer-tools">
            <button aria-label="重置视角" title="重置视角" @click="resetView"><Rotate3D :size="16" /></button>
            <button aria-label="全屏查看" title="全屏查看" @click="toggleFullscreen"><Maximize2 :size="16" /></button>
            <button aria-label="显示参考网格" title="显示参考网格" :class="{ active: showGrid }" @click="showGrid = !showGrid"><Eye :size="16" /></button>
          </div>
        </SectionTitle>
        <div ref="stageRef" class="model-stage">
          <ThreeBuilding ref="viewerRef" :floor="floor" :exploded="exploded" :show-route="showRoute" :show-grid="showGrid" :model="model" />
          <div class="model-hint"><MousePointer2 :size="15" /> 拖动模型自由查看建筑结构</div>
        </div>
        <div v-if="!model" class="floor-switch">
          <button v-for="(name, i) in floorNames" :key="name" :class="{ active: floor === i }" @click="floor = i">
            <span>{{ i === 0 ? 'ALL' : `F${i}` }}</span>{{ name }}
          </button>
        </div>
        <div v-else class="metric-strip">
          <span><i></i>真实米制</span>
          <span v-if="scaleText">比例 {{ scaleText }} · {{ scaleSourceLabel }}</span>
          <span>房间 {{ semanticRoomCount }} · 地面 {{ floorCount }}</span>
        </div>
      </section>
      <aside class="building-sidebar">
        <section class="panel model-data">
          <SectionTitle title="模型数据" subtitle="实时计算参数" />
          <div class="data-cards">
            <div><Building2 /><span>建筑层数<b>{{ model ? '1 图纸层' : '3 层' }}</b></span></div>
            <div><Box /><span>语义墙体<b>{{ model?.semantic ? `${semanticWallCount} 组` : `${vectorCount} 个` }}</b></span></div>
            <div><ScanLine /><span>封闭房间<b>{{ semanticRoomCount }} 个</b></span></div>
            <div><Route /><span>地面/比例<b>{{ semantic ? `${floorCount} 块 · ${scaleText}` : '演示数据' }}</b></span></div>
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
              <p>{{ model?.semantic ? `已按真实米制构建 ${semanticWallCount} 组墙体、${semanticRoomCount} 个房间、${floorCount} 块地面；门窗洞口已保留，出口判定尚未实现。` : model ? `已将 ${vectorCount} 条图纸矢量线转换为 Three.js 空间构件（预览比例约 30 m 跨度），可继续配置火灾场景。` : '墙体、楼板、房间及消防设施已成功转换为三维空间对象，可直接进入推演。' }}</p>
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
</style>

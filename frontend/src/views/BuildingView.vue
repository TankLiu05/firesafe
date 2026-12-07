<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowRight, Box, Building2, Eye, Layers3, Lightbulb, Maximize2, MousePointer2, Rotate3D, Route, ScanLine } from 'lucide-vue-next'
import SectionTitle from '../components/SectionTitle.vue'
import ThreeBuilding from '../components/ThreeBuilding.vue'
import { importedBuildingModel, importedFileName } from '../stores/cad-import'

const floor = ref(0)
const exploded = ref(false)
const showRoute = ref(true)
const model = computed(() => importedBuildingModel.value)
const floorNames = computed(() => model.value ? ['整层建筑', '一层'] : ['整栋建筑', '一层', '二层', '三层'])
const modelTitle = computed(() => model.value ? importedFileName.value.replace(/\.[^.]+$/, '') : '教学楼三维模型')
const vectorCount = computed(() => model.value?.stats.segments ?? 46)
const layerCount = computed(() => model.value?.stats.layers ?? 3)
const semanticWallCount = computed(() => model.value?.semantic?.metadata.wallCenterlines)
const semanticRoomCount = computed(() => model.value?.semantic?.metadata.roomCount)
</script>

<template>
  <div class="page-content building-view">
    <div class="page-heading"><div><span class="eyebrow"><i></i>步骤 2 / 4</span><h2>三维建筑自动生成</h2><p>{{ model?.semantic ? `已识别 ${semanticWallCount} 组墙体和 ${semanticRoomCount} 个封闭房间，并生成可交互建筑模型。` : model ? '根据上传图纸的矢量线段生成轻量三维预览；启动后端后可自动进行墙体语义识别。' : '根据内置图纸解析结果生成可旋转、可分层查看的教学楼三维模型。' }}</p></div><div class="step-chip">流程进度 <b>02</b><span>/ 04</span></div></div>
    <div class="building-layout">
      <section class="panel model-panel">
        <SectionTitle :title="modelTitle" subtitle="可拖拽旋转 · 滚轮缩放 · 按楼层查看" :tag="model ? '上传数据' : '演示模型'">
          <div class="viewer-tools"><button aria-label="旋转模型"><Rotate3D :size="16" /></button><button aria-label="全屏查看"><Maximize2 :size="16" /></button><button aria-label="切换模型可见性"><Eye :size="16" /></button></div>
        </SectionTitle>
        <div class="model-stage"><ThreeBuilding :floor="floor" :exploded="exploded" :show-route="showRoute" :model="model" /><div class="model-hint"><MousePointer2 :size="15" /> 拖动模型自由查看建筑结构</div></div>
        <div class="floor-switch"><button v-for="(name, i) in floorNames" :key="name" :class="{ active: floor === i }" @click="floor = i"><span>{{ i === 0 ? 'ALL' : `F${i}` }}</span>{{ name }}</button></div>
      </section>
      <aside class="building-sidebar">
        <section class="panel model-data">
          <SectionTitle title="模型数据" subtitle="实时计算参数" />
          <div class="data-cards"><div><Building2 /><span>建筑层数<b>{{ model ? '1 图纸层' : '3 层' }}</b></span></div><div><Box /><span>矢量构件<b>{{ vectorCount }} 个</b></span></div><div><ScanLine /><span>图纸图层<b>{{ layerCount }} 层</b></span></div><div><Route /><span>封闭房间<b>{{ semanticRoomCount ?? 0 }} 个</b></span></div></div>
        </section>
        <section class="panel display-setting">
          <SectionTitle title="显示控制" />
          <label><span><Layers3 :size="17" />楼层爆炸视图</span><input v-model="exploded" type="checkbox" /><i></i></label>
          <label><span><Route :size="17" />疏散路径网络</span><input v-model="showRoute" type="checkbox" /><i></i></label>
          <label><span><Lightbulb :size="17" />消防设施标注</span><input type="checkbox" checked /><i></i></label>
        </section>
        <section class="panel generated-note"><div><span><Box :size="20" /></span><div><b>{{ model ? '上传图纸模型构建完成' : '演示模型构建完成' }}</b><p>{{ model?.semantic ? `已识别 ${semanticWallCount} 组墙体和 ${semanticRoomCount} 个封闭房间；门窗开口已保留，当前不自动判断最终出口。` : model ? `已将 ${vectorCount} 条图纸矢量线转换为 Three.js 空间构件，可继续配置火灾场景。` : '墙体、楼板、房间及消防设施已成功转换为三维空间对象，可直接进入推演。' }}</p></div></div><RouterLink to="/simulation" class="primary-button">配置火灾推演 <ArrowRight :size="17" /></RouterLink></section>
      </aside>
    </div>
  </div>
</template>

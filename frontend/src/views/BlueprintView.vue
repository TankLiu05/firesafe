<script setup lang="ts">
import { computed, defineAsyncComponent, ref } from 'vue'
import {
  AlertTriangle, ArrowRight, Check, CircleCheck, Cloud, Database, Download, FileCode2,
  FileText, LoaderCircle, UploadCloud,
} from 'lucide-vue-next'
import 'dxf-vuer/style.css'
import CadPlan from '../components/CadPlan.vue'
import SectionTitle from '../components/SectionTitle.vue'
import StepNav from '../components/StepNav.vue'
import {
  cloudBuildingId, cloudDxfFileName, cloudModelFileName, cloudSaveError, cloudSaveState,
  importedBuildingModel, importedDxfData, importedFileName, importedSavedAt,
  importStorageState, persistBuildingToCloud, persistImportedDrawing, projectFilePath, projectFileState,
} from '../stores/cad-import'
import { buildingDxfUrl, buildingModelUrl } from '../services/building-api'
import type { BuildingModel } from '../types/building-model'
import { isSemanticModelV2 } from '../types/building-model'
import { downloadBuildingModule } from '../utils/building-module'

const DXFViewer = defineAsyncComponent(() => import('dxf-vuer').then((module) => module.DXFViewer))

type ParseStatus = 'idle' | 'loading' | 'done' | 'error'

const fileInput = ref<HTMLInputElement>()
const status = ref<ParseStatus>(importedBuildingModel.value ? 'done' : 'idle')
const progress = ref(importedBuildingModel.value ? 100 : 0)
const stageText = ref('等待选择图纸')
const errorMessage = ref('')
const dragging = ref(false)
const fileSize = ref('')

// Semantic conversion calibration: 1 drawing unit = scale metres.
const scaleInput = ref('')
const autoScale = ref(true)
const wallHeight = ref(3)
const wallThickness = ref(0.2)

const model = computed(() => importedBuildingModel.value)
const semantic = computed(() => model.value?.semantic ?? null)
const semanticV2 = computed(() => (isSemanticModelV2(semantic.value) ? semantic.value : null))
const semanticWarnings = computed(() => semantic.value?.warnings ?? [])
const dxfData = computed(() => importedDxfData.value)
const previewSegments = computed(() => model.value?.segments.slice(0, 2800) ?? [])
const scaleSourceLabel = computed(() => {
  const source = semantic.value?.source.scaleSource
  if (source === 'manual') return '手动校准'
  if (source === 'units') return '来自图纸单位（$INSUNITS）'
  if (source === 'inferred') return '按图幅跨度自动推断'
  return '默认 1:1'
})
const scaleText = computed(() => {
  const value = semantic.value?.source.scaleToMeters
  return value === undefined ? '' : `1 绘图单位 = ${Number(value.toFixed(4))} 米`
})
const savedTimeText = computed(() => {
  if (!importedSavedAt.value) return ''
  return new Date(importedSavedAt.value).toLocaleString('zh-CN', { hour12: false })
})
const resultItems = computed(() => {
  const stats = model.value?.stats
  if (!stats) return [
    ['空间区域', '6', '个房间'], ['墙体线段', '24', '段'], ['门窗构件', '18', '处'],
    ['消防设备', '60', '个节点'], ['安全出口', '4', '个'], ['识别精度', '96.8', '%'],
  ]
  const parsed = semantic.value
  return [
    ['矢量线段', String(stats.segments), '段'],
    ['语义墙体', parsed ? String(parsed.metadata.wallCenterlines) : String(stats.walls || stats.segments), parsed ? '组' : '段'],
    ['门窗构件', parsed ? `${parsed.metadata.doorCount} / ${parsed.metadata.windowCount}` : String(stats.doors + stats.windows), parsed ? '门 / 窗' : '处'],
    ['封闭房间', String(parsed?.metadata.roomCount ?? 0), '个'],
    ['地面构件', String(semanticV2.value?.floors.length ?? 0), '块'],
    ['文字标注', String(stats.labels), '项'],
  ]
})

const formatSize = (size: number) => size < 1024 * 1024 ? `${(size / 1024).toFixed(1)} KB` : `${(size / 1024 / 1024).toFixed(2)} MB`

function openFilePicker() {
  if (status.value !== 'loading') fileInput.value?.click()
}

async function handleFile(file?: File) {
  if (!file) return
  const extension = file.name.split('.').pop()?.toLowerCase()
  if (extension !== 'dxf' && extension !== 'pdf') {
    status.value = 'error'; errorMessage.value = '当前仅支持 DXF 和矢量 PDF 文件，请重新选择。'; return
  }
  if (file.size > 25 * 1024 * 1024) {
    status.value = 'error'; errorMessage.value = '文件超过 25 MB，请精简图纸后重试。'; return
  }

  status.value = 'loading'; progress.value = 12; errorMessage.value = ''; fileSize.value = formatSize(file.size)
  importedFileName.value = file.name
  stageText.value = extension === 'dxf' ? '读取 DXF 图层与实体…' : '加载 PDF 第一页矢量内容…'

  try {
    const { importDxf, importPdf } = await import('../utils/cad-import')
    await new Promise((resolve) => window.setTimeout(resolve, 180))
    progress.value = 42
    let nextModel: BuildingModel
    if (extension === 'dxf') {
      const result = await importDxf(file)
      nextModel = result.model
      importedDxfData.value = result.dxfData
      stageText.value = '识别墙体、门窗与房间结构…'
      try {
        const { convertDxfToSemanticModel } = await import('../services/floorviz-converter')
        const parsedScale = Number.parseFloat(scaleInput.value)
        nextModel.semantic = await convertDxfToSemanticModel(file, {
          scale: Number.isFinite(parsedScale) && parsedScale > 0 ? parsedScale : undefined,
          autoScale: autoScale.value,
          wallHeight: wallHeight.value,
          wallThickness: wallThickness.value,
        })
        stageText.value = '语义规则引擎识别完成'
      } catch {
        stageText.value = '后端识别暂不可用，使用本地矢量模型'
      }
    } else {
      nextModel = await importPdf(file)
      importedDxfData.value = null
      stageText.value = '归一化 PDF 矢量路径…'
    }
    progress.value = 82
    importedBuildingModel.value = nextModel
    stageText.value = '正在保存 JS 建筑数据…'; progress.value = 92
    const persisted = await persistImportedDrawing(nextModel)
    let cloudSaved = false
    if (extension === 'dxf') {
      stageText.value = '正在上传 DXF 与三维模型到服务器…'; progress.value = 96
      cloudSaved = await persistBuildingToCloud(file, nextModel)
    }
    await new Promise((resolve) => window.setTimeout(resolve, 180))
    progress.value = 100; status.value = 'done'
    if (extension === 'dxf') {
      stageText.value = persisted && cloudSaved
        ? '模型、工程 JS 与服务器资产均已保存'
        : cloudSaved
          ? '服务器资产已保存，浏览器本地保存失败'
          : persisted ? '本地已保存，服务器资产上传失败' : '模型已生成，保存失败'
    } else {
      stageText.value = persisted && projectFileState.value === 'saved'
        ? 'PDF 模型数据与工程 JS 文件已自动更新'
        : persisted ? 'PDF 模型已保存，工程文件暂未更新' : '模型已生成，但浏览器保存失败'
    }
  } catch (error) {
    importedBuildingModel.value = null; importedDxfData.value = null
    status.value = 'error'; progress.value = 0
    errorMessage.value = error instanceof Error ? error.message : '图纸解析失败，请检查文件后重试。'
  } finally {
    if (fileInput.value) fileInput.value.value = ''
  }
}

function onFileChange(event: Event) {
  handleFile((event.target as HTMLInputElement).files?.[0])
}

function onDrop(event: DragEvent) {
  dragging.value = false
  handleFile(event.dataTransfer?.files?.[0])
}

function exportModule() {
  if (model.value) downloadBuildingModule(model.value)
}

async function loadSample() {
  const response = await fetch('/samples/firesafe-floor.dxf')
  const blob = await response.blob()
  await handleFile(new File([blob], 'FireSafe教学楼示例.dxf', { type: 'application/dxf' }))
}
</script>

<template>
  <div class="page-content blueprint-view">
    <div class="page-heading">
      <div><StepNav /><h2>建筑图纸解析</h2><p>上传 DXF 或矢量 PDF，在浏览器中提取线段、图层与建筑结构，并生成 Three.js 建筑数据。</p></div>
    </div>

    <div class="blueprint-layout">
      <section class="panel upload-panel">
        <SectionTitle title="图纸输入" subtitle="支持 DXF / 矢量 PDF · 最大 25 MB" />
        <input ref="fileInput" class="visually-hidden" type="file" accept=".dxf,.pdf,application/pdf" @change="onFileChange" />
        <div
          class="upload-zone"
          :class="{ analyzed: status === 'done', error: status === 'error', dragging }"
          role="button"
          tabindex="0"
          :aria-busy="status === 'loading'"
          aria-label="选择 DXF 或 PDF 图纸"
          @click="openFilePicker"
          @keydown.enter="openFilePicker"
          @keydown.space.prevent="openFilePicker"
          @dragenter.prevent="dragging = true"
          @dragover.prevent="dragging = true"
          @dragleave.prevent="dragging = false"
          @drop.prevent="onDrop"
        >
          <div class="upload-icon">
            <UploadCloud v-if="status === 'idle'" :size="30" />
            <LoaderCircle v-else-if="status === 'loading'" class="spin" :size="30" />
            <CircleCheck v-else-if="status === 'done'" :size="30" />
            <AlertTriangle v-else :size="30" />
          </div>
          <template v-if="status === 'idle'">
            <b>选择或拖入建筑图纸</b><span>DXF 可保留图层，PDF 需为矢量图纸</span><span class="upload-action">选择文件</span>
          </template>
          <template v-else-if="status === 'loading'">
            <b>正在解析 {{ importedFileName }}</b><span>{{ stageText }}</span>
            <div class="progress" role="progressbar" :aria-valuenow="progress" aria-valuemin="0" aria-valuemax="100"><i :style="{ width: `${progress}%` }"></i></div><strong>{{ progress }}%</strong>
          </template>
          <template v-else-if="status === 'done'">
            <b>{{ importedFileName }}</b><span>已生成 {{ model?.stats.segments }} 条可计算矢量线段</span><span class="upload-action">更换图纸</span>
          </template>
          <template v-else>
            <b>图纸解析失败</b><span class="upload-error" role="alert">{{ errorMessage }}</span><span class="upload-action">重新选择</span>
          </template>
        </div>

        <div v-if="model" class="file-card">
          <div><FileText :size="19" /><span><b>{{ importedFileName }}</b><small>{{ fileSize || model.source.fileType.toUpperCase() }} · {{ model.source.fileType.toUpperCase() }} 图纸</small></span></div><Check :size="17" />
        </div>
        <div class="calibration-card">
          <div class="calibration-head"><span>识别参数</span><small>比例与几何参数 · 仅对 DXF 后端识别生效</small></div>
          <label class="cal-row">
            <span>比例（1 绘图单位 = ? 米）</span>
            <input v-model="scaleInput" class="cal-input" type="number" min="0" step="0.0001" placeholder="留空自动推断" />
          </label>
          <label class="cal-row">
            <span>墙高 <b>{{ wallHeight.toFixed(1) }} m</b></span>
            <input v-model.number="wallHeight" type="range" min="2" max="6" step="0.1" />
          </label>
          <label class="cal-row">
            <span>墙厚 <b>{{ wallThickness.toFixed(2) }} m</b></span>
            <input v-model.number="wallThickness" type="range" min="0.05" max="0.6" step="0.05" />
          </label>
          <label class="cal-check"><input v-model="autoScale" type="checkbox" /> 允许按图幅跨度自动推断比例</label>
        </div>
        <div class="analysis-model">
          <div><FileCode2 :size="17" /><span><b>{{ model?.semantic ? 'dxf-kit + 语义规则引擎 v2' : 'dxf-kit + PDF.js' }}</b><small>{{ model?.semantic ? '二维图纸保真预览 · 三维结构语义识别' : '浏览器本地解析 · 后端不可用时自动降级' }}</small></span></div><em>{{ model ? '数据就绪' : '等待图纸' }}</em>
        </div>
        <div class="storage-card" role="status" aria-atomic="true">
          <div><Database :size="17" /><span><b>浏览器模型仓库</b><small v-if="importStorageState === 'saved'">已保存 · {{ savedTimeText }}</small><small v-else-if="importStorageState === 'saving'">正在持久化数据…</small><small v-else-if="importStorageState === 'error'">保存失败，可重新上传重试</small><small v-else>上传后自动保存</small></span></div>
          <em :class="importStorageState">{{ importStorageState === 'saved' ? '持久化' : importStorageState === 'saving' ? '保存中' : importStorageState === 'error' ? '异常' : '待保存' }}</em>
        </div>
        <div class="storage-card project-file-card" role="status" aria-atomic="true">
          <div><FileCode2 :size="17" /><span><b>工程 JS 模型</b><small v-if="projectFileState === 'saved'">已替换 · {{ projectFilePath }}</small><small v-else-if="projectFileState === 'saving'">正在替换当前模型文件…</small><small v-else-if="projectFileState === 'error'">写入失败，请确认使用 npm run dev 启动</small><small v-else-if="projectFileState === 'unavailable'">生产环境仅保存在浏览器中</small><small v-else>解析后自动替换当前文件</small></span></div>
          <em :class="projectFileState">{{ projectFileState === 'saved' ? '已替换' : projectFileState === 'saving' ? '写入中' : projectFileState === 'error' ? '异常' : '待生成' }}</em>
        </div>
        <div class="storage-card cloud-asset-card" role="status" aria-atomic="true">
          <div>
            <Cloud :size="17" />
            <span>
              <b>服务器建筑资产</b>
              <small v-if="cloudSaveState === 'saved'">已上传 DXF + JS 模型 · ID {{ cloudBuildingId }}</small>
              <small v-else-if="cloudSaveState === 'saving'">正在上传 DXF 与三维模型…</small>
              <small v-else-if="cloudSaveState === 'error'">{{ cloudSaveError }}</small>
              <small v-else-if="model && model.source.fileType === 'pdf'">PDF 图纸暂不支持云端保存</small>
              <small v-else>上传 DXF 后自动同步到服务器</small>
            </span>
          </div>
          <em :class="cloudSaveState === 'saved' ? 'saved' : cloudSaveState === 'saving' ? 'saving' : cloudSaveState === 'error' ? 'error' : ''">
            {{ cloudSaveState === 'saved' ? '已上传' : cloudSaveState === 'saving' ? '上传中' : cloudSaveState === 'error' ? '异常' : '待上传' }}
          </em>
        </div>
        <div v-if="cloudSaveState === 'saved' && cloudBuildingId" class="cloud-asset-links">
          <a :href="buildingDxfUrl(cloudBuildingId)" target="_blank" rel="noreferrer"><Download :size="14" />{{ cloudDxfFileName || '下载 DXF' }}</a>
          <a :href="buildingModelUrl(cloudBuildingId)" target="_blank" rel="noreferrer"><Download :size="14" />{{ cloudModelFileName || '下载 JS 模型' }}</a>
        </div>
        <button class="export-js-button" :disabled="!model" @click="exportModule"><Download :size="17" />下载 building-model.js</button>
        <button class="sample-dxf-button" :disabled="status === 'loading'" @click="loadSample">没有图纸？加载内置 DXF 示例</button>
      </section>

      <div class="cad-column">
        <section class="panel cad-workbench">
        <SectionTitle title="图纸解析工作台" :subtitle="model ? `${model.source.fileType.toUpperCase()} 图纸 · ${model.stats.segments} 条矢量线段` : '上传图纸后将在此处显示真实解析结果'" :tag="model ? '真实数据' : '演示图纸'">
        </SectionTitle>
        <div class="cad-large" :class="{ 'dxf-preview-host': dxfData }">
          <DXFViewer
            v-if="dxfData"
            :dxf-data="dxfData"
            :file-name="importedFileName"
            dark-theme show-reset-button show-layer-panel show-coordinates show-zoom-level show-rulers
            show-measure-button show-measure-area-button picking-enabled
          />
          <svg v-else-if="model" class="pdf-vector-preview" :viewBox="`0 0 ${model.canvas.width} ${model.canvas.height}`" role="img" aria-label="已保存建筑矢量图纸预览">
            <line v-for="line in previewSegments" :key="line.id" :x1="line.start.x" :y1="line.start.y" :x2="line.end.x" :y2="line.end.y" />
          </svg>
          <CadPlan v-else active-room="R103" />
          <div v-if="status === 'loading'" class="scan-beam" :style="{ top: `${Math.max(5, progress * .9)}%` }"></div>
        </div>
        <div class="cad-statusbar"><span>{{ model ? `${model.canvas.width.toFixed(0)} × ${model.canvas.height.toFixed(0)} drawing-unit` : '示例坐标系' }}</span><span>{{ dxfData ? 'DXF WebGL' : model ? `${model.source.fileType.toUpperCase()} Vector` : '内置示例' }}</span><span><i></i>{{ model ? '解析数据已同步' : '等待上传图纸' }}</span></div>
        </section>

        <section class="panel recognition-results">
      <SectionTitle title="结构化识别结果" :subtitle="model ? '解析数据可下载为 JS 模块，也可直接进入三维模型生成' : '上传图纸后自动更新统计信息'" :tag="model ? '解析完成' : '演示数据'" />
      <div class="result-stats">
        <div v-for="item in resultItems" :key="item[0]" :class="{ 'is-empty': item[1] === '0' }">
          <span class="result-check" aria-hidden="true"><Check :size="12" /></span>
          <b class="result-label">{{ item[0] }}</b>
          <span class="result-value">{{ item[1] }}<small>{{ item[2] }}</small></span>
        </div>
      </div>
      <div v-if="semantic" class="recognition-diagnostics">
        <div class="diag-row">
          <span>识别比例</span><b>{{ scaleText }}</b><small>{{ scaleSourceLabel }}</small>
        </div>
        <div v-if="semanticWarnings.length" class="diag-warnings">
          <div v-for="warning in semanticWarnings" :key="warning"><AlertTriangle :size="14" /><span>{{ warning }}</span></div>
        </div>
      </div>
      <div class="recognition-footer">
        <RouterLink to="/building" class="primary-button">打开 3D 建筑模型 <ArrowRight :size="17" /></RouterLink>
      </div>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.calibration-card { margin-top: 12px; padding: 14px; border: 1px solid var(--color-border); border-radius: 6px; background: #f8fafc; }
.calibration-head { display: flex; flex-direction: column; gap: 3px; margin-bottom: 12px; }
.calibration-head span { color: #1e293b; font-size: 12px; font-weight: 600; }
.calibration-head small { color: #64748b; font-size: 11px; }
.cal-row { display: flex; flex-direction: column; gap: 6px; margin-bottom: 10px; }
.cal-row > span { display: flex; justify-content: space-between; align-items: baseline; color: #475569; font-size: 11px; }
.cal-row b { color: #1d4ed8; font-family: var(--font-mono); font-weight: 600; }
.cal-row input[type="range"] { width: 100%; accent-color: #2563eb; }
.cal-input { height: 32px; padding: 0 10px; border: 1px solid var(--color-border); border-radius: 5px; background: #fff; color: #1e293b; font-family: var(--font-mono); font-size: 12px; }
.cal-input:focus { border-color: #93c5fd; outline: none; }
.cal-check { display: flex; align-items: center; gap: 8px; color: #475569; font-size: 11px; }
.cal-check input { accent-color: #2563eb; }
.recognition-diagnostics { margin: 0 12px 12px; padding: 12px 14px; border: 1px solid var(--color-border); border-radius: 6px; background: #fff; }
.diag-row { display: flex; align-items: baseline; gap: 10px; color: #64748b; font-size: 12px; }
.diag-row b { color: #1e293b; font-family: var(--font-mono); font-weight: 600; }
.diag-row small { color: #94a3b8; }
.diag-warnings { margin-top: 8px; display: flex; flex-direction: column; gap: 6px; }
.diag-warnings > div { display: flex; align-items: flex-start; gap: 7px; color: #b45309; font-size: 11px; line-height: 1.5; }
.diag-warnings svg { flex-shrink: 0; margin-top: 1px; }
.cloud-asset-links { display: flex; flex-wrap: wrap; gap: 8px; margin: -2px 14px 12px; }
.cloud-asset-links a { display: inline-flex; align-items: center; gap: 5px; padding: 5px 9px; color: #1d4ed8; border: 1px solid #bfdbfe; border-radius: 5px; background: #eff6ff; font-size: 11px; text-decoration: none; }
.cloud-asset-links a:hover { border-color: #93c5fd; background: #dbeafe; }
</style>

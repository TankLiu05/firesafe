<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  AlertTriangle, ArrowRight, Check, ChevronDown, CircleCheck, Cloud, Database, Download, FileCode2,
  FileText, LoaderCircle, UploadCloud,
} from 'lucide-vue-next'
import 'dxf-vuer/style.css'
import SectionTitle from '../components/SectionTitle.vue'
import StepNav from '../components/StepNav.vue'
import {
  cloudBuildingId, cloudDxfFileName, cloudModelFileName, cloudSaveError, cloudSaveState,
  importedBuildingModel, importedDxfData, importedFileName, importedSavedAt,
  importStorageState, persistBuildingToCloud, persistImportedDrawing,
} from '../stores/cad-import'
import { buildingDxfUrl, buildingModelUrl } from '../services/building-api'
import type { BuildingModel, SemanticBuildingModel } from '../types/building-model'
import { isSemanticModelV2 } from '../types/building-model'
import { downloadBuildingModule } from '../utils/building-module'

const DXFViewer = defineAsyncComponent(() => import('dxf-vuer').then((module) => module.DXFViewer))

type ParseStatus = 'idle' | 'loading' | 'done' | 'error'

const fileInput = ref<HTMLInputElement>()
const cadHost = ref<HTMLElement>()
const dxfViewerRef = ref<{ resize?: () => void; resetView?: () => void; zoomToLayer?: (layerName: string) => void }>()
let cadResizeObserver: ResizeObserver | undefined

function onDxfLoaded() {
  void nextTick(() => {
    dxfViewerRef.value?.resize?.()
    const entityLayers = Array.from(new Set(dxfData.value?.entities.map((entity) => entity.layer).filter(Boolean) as string[]))
    const wallLayer = entityLayers.find((name) => /^(a-)?wall$/i.test(name)) ?? entityLayers.find((name) => /wall|墙/i.test(name))
    if (wallLayer && dxfViewerRef.value?.zoomToLayer) {
      dxfViewerRef.value.zoomToLayer(wallLayer)
    } else {
      dxfViewerRef.value?.resetView?.()
    }
  })
}

onMounted(() => {
  if (!cadHost.value) return
  cadResizeObserver = new ResizeObserver(() => {
    dxfViewerRef.value?.resize?.()
  })
  cadResizeObserver.observe(cadHost.value)
})

onBeforeUnmount(() => {
  cadResizeObserver?.disconnect()
})
const status = ref<ParseStatus>(importedBuildingModel.value ? 'done' : 'idle')
const progress = ref(importedBuildingModel.value ? 100 : 0)
const stageText = ref('等待选择图纸')
const errorMessage = ref('')
const importWarning = ref('')
const warningsExpanded = ref(false)
const dragging = ref(false)
const fileSize = ref('')

// Semantic conversion calibration: 1 drawing unit = scale metres.
const scaleInput = ref('')
const autoScale = ref(true)
const wallHeight = ref(3)
const useDrawingWallHeight = ref(true)
const wallThickness = ref(0.2)

const model = computed(() => importedBuildingModel.value)
const semantic = computed(() => model.value?.semantic ?? null)
const semanticV2 = computed(() => (isSemanticModelV2(semantic.value) ? semantic.value : null))
const semanticWarnings = computed(() => semantic.value?.warnings ?? [])
const allWarnings = computed(() => (importWarning.value ? [importWarning.value, ...semanticWarnings.value] : semanticWarnings.value))
const dxfData = computed(() => importedDxfData.value)
const previewPath = computed(() => model.value?.segments
  .map(({ start, end }) => `M${start.x} ${start.y}L${end.x} ${end.y}`).join(' ') ?? '')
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
    ['语义墙体', '0', '组'], ['门构件', '0', '樘'], ['窗构件', '0', '扇'],
    ['封闭房间', '0', '个'], ['矢量线段', '0', '段'], ['文字标注', '0', '项'],
  ]
  const parsed = semantic.value
  const slidingCount = parsed?.doors.filter((door) => 'doorMotion' in door && door.doorMotion === 'sliding').length ?? 0
  const doorUnit = parsed && slidingCount ? `樘（含 ${slidingCount} 推拉）` : '樘'
  const elevatorCount = parsed?.metadata.elevatorCount ?? 0
  const stairCount = parsed?.metadata.stairCount ?? 0
  const extraFacilities = [elevatorCount ? `${elevatorCount} 电梯` : '', stairCount ? `${stairCount} 楼梯` : ''].filter(Boolean).join(' · ')
  return [
    ['语义墙体', parsed ? String(parsed.metadata.wallCenterlines) : String(stats.walls || stats.segments), parsed ? '组中心线' : '段'],
    ['门构件', parsed ? String(parsed.metadata.doorCount) : String(stats.doors), parsed ? doorUnit : '处'],
    ['窗构件', parsed ? String(parsed.metadata.windowCount) : String(stats.windows), parsed ? '扇' : '处'],
    ['封闭房间', String(parsed?.metadata.roomCount ?? 0), extraFacilities ? `个（${extraFacilities}）` : '个'],
    ['矢量线段', String(stats.segments), '段'],
    ['文字标注', String(stats.labels), '项'],
  ]
})

const formatSize = (size: number) => size < 1024 * 1024 ? `${(size / 1024).toFixed(1)} KB` : `${(size / 1024 / 1024).toFixed(2)} MB`

function openFilePicker() {
  if (status.value !== 'loading') fileInput.value?.click()
}

async function handleFile(file?: File) {
  if (!file || status.value === 'loading') return
  const extension = file.name.split('.').pop()?.toLowerCase()
  if (extension !== 'dxf' && extension !== 'pdf') {
    status.value = 'error'; errorMessage.value = '当前仅支持 DXF 和矢量 PDF 文件，请重新选择。'; return
  }
  if (file.size > 25 * 1024 * 1024) {
    status.value = 'error'; errorMessage.value = '文件超过 25 MB，请精简图纸后重试。'; return
  }

  status.value = 'loading'; progress.value = 12; errorMessage.value = ''; fileSize.value = formatSize(file.size)
  importWarning.value = ''
  importedFileName.value = file.name
  stageText.value = extension === 'dxf' ? '读取 DXF 图层与实体…' : '加载 PDF 第一页矢量内容…'

  try {
    const { importDxf, importPdf } = await import('../utils/cad-import')
    await new Promise((resolve) => window.setTimeout(resolve, 180))
    progress.value = 42
    let nextModel: BuildingModel
    let previewDxf: string | undefined
    if (extension === 'dxf') {
      let semanticModel: SemanticBuildingModel | undefined
      stageText.value = '识别墙体、门窗与房间结构…'
      try {
        const { convertDxfToSemanticModel } = await import('../services/floorviz-converter')
        const parsedScale = Number.parseFloat(scaleInput.value)
        const conversion = await convertDxfToSemanticModel(file, {
          scale: Number.isFinite(parsedScale) && parsedScale > 0 ? parsedScale : undefined,
          autoScale: autoScale.value,
          wallHeight: useDrawingWallHeight.value ? undefined : wallHeight.value,
          wallThickness: wallThickness.value,
        })
        semanticModel = conversion.semantic
        previewDxf = conversion.previewDxf
      } catch {
        importWarning.value = '后端结构识别暂不可用，当前显示原图的本地解析结果。'
      }
      let result: Awaited<ReturnType<typeof importDxf>> | undefined
      if (previewDxf) {
        try {
          result = await importDxf(file, previewDxf)
        } catch {
          previewDxf = undefined
          importWarning.value = '兼容 DXF 预览读取失败，当前显示原图，结构识别结果仍可查看。'
        }
      }
      result ??= await importDxf(file)
      nextModel = result.model
      nextModel.semantic = semanticModel
      importedDxfData.value = result.dxfData
    } else {
      nextModel = await importPdf(file)
      importedDxfData.value = null
      stageText.value = '归一化 PDF 矢量路径…'
    }
    progress.value = 82
    importedBuildingModel.value = nextModel
    stageText.value = '正在保存图纸模型数据…'; progress.value = 92
    const persisted = await persistImportedDrawing(nextModel, previewDxf)
    let cloudSaved = false
    if (extension === 'dxf') {
      stageText.value = '正在同步 DXF 与精简 JS 模型到服务器…'; progress.value = 96
      cloudSaved = await persistBuildingToCloud(file, nextModel)
    }
    await new Promise((resolve) => window.setTimeout(resolve, 180))
    progress.value = 100; status.value = 'done'
    if (extension === 'dxf') {
      stageText.value = persisted && cloudSaved
        ? '本地模型与服务器资产均已保存'
        : cloudSaved
          ? '服务器资产已保存，浏览器本地缓存失败'
          : persisted ? '浏览器本地已保存，服务器资产未同步' : '模型已生成，保存失败'
    } else {
      stageText.value = persisted ? 'PDF 矢量模型已保存到浏览器仓库' : '模型已生成，但浏览器保存失败'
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
          <div class="calibration-head"><span>识别参数</span><small>比例与几何默认参数 · 上传 DXF 时生效</small></div>
          <div class="cal-grid">
            <label class="cal-row cal-span-2">
              <span>比例校准（1 绘图单位 = ? 米）</span>
              <input v-model="scaleInput" class="cal-input" type="number" min="0" step="0.0001" placeholder="留空自动推断（推荐）" />
            </label>
            <label class="cal-row">
              <span>{{ useDrawingWallHeight ? '缺省墙高' : '覆盖墙高' }} <b>{{ wallHeight.toFixed(1) }} m</b></span>
              <input v-model.number="wallHeight" :disabled="useDrawingWallHeight" type="range" min="2" max="6" step="0.1" />
            </label>
            <label class="cal-row">
              <span>缺省墙厚 <b>{{ wallThickness.toFixed(2) }} m</b></span>
              <input v-model.number="wallThickness" type="range" min="0.05" max="0.6" step="0.05" />
            </label>
          </div>
          <div class="cal-checks">
            <label class="cal-check"><input v-model="useDrawingWallHeight" type="checkbox" /> 优先读取图纸墙高</label>
            <label class="cal-check"><input v-model="autoScale" type="checkbox" /> 允许按图幅跨度推断比例</label>
          </div>
        </div>
        <div class="analysis-model">
          <div><FileCode2 :size="17" /><span><b>{{ model?.semantic ? 'dxf-kit + 语义规则引擎 v2' : 'dxf-kit + PDF.js' }}</b><small>{{ model?.semantic ? '二维图纸保真预览 · 墙/门/窗语义识别' : '浏览器本地解析 · 后端不可用时自动降级' }}</small></span></div><em>{{ model ? '数据就绪' : '等待图纸' }}</em>
        </div>
        <div class="storage-card" role="status" aria-atomic="true">
          <div><Database :size="17" /><span><b>浏览器模型仓库</b><small v-if="importStorageState === 'saved'">已持久化 · {{ savedTimeText }}</small><small v-else-if="importStorageState === 'saving'">正在持久化数据…</small><small v-else-if="importStorageState === 'error'">保存失败，可重新上传重试</small><small v-else>上传后自动缓存到 IndexedDB</small></span></div>
          <em :class="importStorageState">{{ importStorageState === 'saved' ? '已保存' : importStorageState === 'saving' ? '保存中' : importStorageState === 'error' ? '异常' : '待保存' }}</em>
        </div>
        <div class="storage-card cloud-asset-card" role="status" aria-atomic="true">
          <div>
            <Cloud :size="17" />
            <span>
              <b>服务器建筑资产</b>
              <small v-if="cloudSaveState === 'saved'">已同步 DXF + 精简 JS · ID {{ cloudBuildingId }}</small>
              <small v-else-if="cloudSaveState === 'saving'">正在同步 DXF 与三维模型…</small>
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
        <button class="export-js-button" :disabled="!model" @click="exportModule"><Download :size="17" />导出精简 building-model.js</button>
        <button class="sample-dxf-button" :disabled="status === 'loading'" @click="loadSample">没有图纸？加载内置 DXF 示例</button>
      </section>

      <div class="cad-column">
        <section class="panel cad-workbench">
        <SectionTitle title="图纸解析工作台" :subtitle="model ? `${model.source.fileType.toUpperCase()} 图纸 · ${model.stats.segments} 条矢量线段` : '上传图纸后将在此处显示真实解析结果'" :tag="model ? '已解析' : '待导入'">
        </SectionTitle>
        <div ref="cadHost" class="cad-large" :class="{ 'dxf-preview-host': dxfData }">
          <DXFViewer
            v-if="dxfData"
            ref="dxfViewerRef"
            :dxf-data="dxfData"
            :file-name="importedFileName"
            dark-theme show-reset-button show-layer-panel show-coordinates show-zoom-level show-rulers
            show-measure-button show-measure-area-button picking-enabled
            @dxf-loaded="onDxfLoaded"
          />
          <svg v-else-if="model" class="pdf-vector-preview" :viewBox="`0 0 ${model.canvas.width} ${model.canvas.height}`" role="img" aria-label="已保存建筑矢量图纸预览">
            <path :d="previewPath" fill="none" />
          </svg>
          <div v-else class="cad-empty-hint">
            <UploadCloud :size="36" />
            <b>等待上传建筑图纸</b>
            <span>支持拖入 DXF 或矢量 PDF 文件到左侧上传区，解析后在此显示完整图层与结构视图</span>
          </div>
          <div v-if="status === 'loading'" class="scan-beam" :style="{ top: `${Math.max(5, progress * .9)}%` }"></div>
        </div>
        <div class="cad-statusbar"><span>{{ model ? `${model.canvas.width.toFixed(0)} × ${model.canvas.height.toFixed(0)} drawing-unit` : '--' }}</span><span>{{ dxfData ? 'DXF WebGL' : model ? `${model.source.fileType.toUpperCase()} Vector` : '待导入' }}</span><span><i></i>{{ model ? '解析数据已同步' : '等待上传图纸' }}</span></div>
        </section>

        <section class="panel recognition-results">
      <SectionTitle title="结构化识别结果" :subtitle="model ? '解析完成，可直接进入二维核对或三维模型生成' : '上传图纸后自动更新统计信息'" :tag="model ? '解析完成' : '待解析'" />
      <div class="result-stats">
        <div v-for="item in resultItems" :key="item[0]" :class="{ 'is-empty': item[1] === '0' }">
          <span class="result-check" aria-hidden="true"><Check :size="12" /></span>
          <div class="result-copy">
            <b class="result-label">{{ item[0] }}</b>
            <span class="result-value">{{ item[1] }}<small>{{ item[2] }}</small></span>
          </div>
        </div>
      </div>
      <div v-if="allWarnings.length && warningsExpanded" class="diag-warnings-drawer">
        <div v-for="warning in allWarnings" :key="warning"><AlertTriangle :size="14" /><span>{{ warning }}</span></div>
      </div>
      <div class="recognition-footer">
        <div class="diag-inline">
          <span v-if="semantic" class="diag-scale">比例 <b>{{ scaleText }}</b><small>· {{ scaleSourceLabel }}</small></span>
          <button
            v-if="allWarnings.length"
            type="button"
            class="diag-toggle"
            :aria-expanded="warningsExpanded"
            @click="warningsExpanded = !warningsExpanded"
          >
            <AlertTriangle :size="13" />
            <span>{{ allWarnings.length }} 条解析提示</span>
            <ChevronDown :size="13" :class="{ rotated: warningsExpanded }" />
          </button>
        </div>
        <div class="footer-actions">
          <RouterLink to="/plan" class="primary-button">核对二维平面图 <ArrowRight :size="16" /></RouterLink>
          <RouterLink to="/building" class="secondary-button">直接查看 3D 模型 <ArrowRight :size="15" /></RouterLink>
        </div>
      </div>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.pdf-vector-preview path { stroke: #74d8f7; stroke-width: 1.25; vector-effect: non-scaling-stroke; }
.cad-empty-hint { width: 100%; height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; color: #94a3b8; text-align: center; padding: 24px; }
.cad-empty-hint svg { color: #38bdf8; }
.cad-empty-hint b { color: #e2e8f0; font-size: 14px; }
.cad-empty-hint span { max-width: 360px; font-size: 12px; line-height: 1.6; }
.calibration-card { margin: 0 14px 8px; padding: 10px 12px; border: 1px solid var(--color-border); border-radius: 6px; background: #f8fafc; }
.calibration-head { display: flex; flex-direction: column; gap: 2px; margin-bottom: 8px; }
.calibration-head span { color: #1e293b; font-size: 12px; font-weight: 600; }
.calibration-head small { color: #475569; font-size: 11px; }
.cal-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.cal-span-2 { grid-column: 1 / -1; }
.cal-row { display: flex; flex-direction: column; gap: 4px; }
.cal-row > span { display: flex; justify-content: space-between; align-items: baseline; color: #334155; font-size: 11px; }
.cal-row b { color: #1d4ed8; font-family: var(--font-mono); font-weight: 600; }
.cal-row input[type="range"] { width: 100%; accent-color: #2563eb; cursor: pointer; }
.cal-input { height: 32px; padding: 0 10px; border: 1px solid var(--color-border-strong); border-radius: 5px; background: #fff; color: #0f172a; font-family: var(--font-mono); font-size: 12px; }
.cal-input:focus { border-color: #2563eb; outline: 2px solid rgba(37, 99, 235, .2); outline-offset: 1px; }
.cal-checks { display: flex; flex-direction: column; gap: 5px; margin-top: 8px; padding-top: 7px; border-top: 1px solid var(--color-border); }
.cal-check { display: flex; align-items: center; gap: 8px; color: #334155; font-size: 12px; cursor: pointer; }
.cal-check input { width: 15px; height: 15px; accent-color: #2563eb; cursor: pointer; }
.diag-inline { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; min-width: 0; }
.diag-scale { display: inline-flex; align-items: baseline; gap: 6px; color: #475569; font-size: 12px; }
.diag-scale b { color: #0f172a; font-family: var(--font-mono); font-weight: 600; }
.diag-scale small { color: #64748b; font-size: 11px; }
.diag-toggle { display: inline-flex; align-items: center; gap: 5px; min-height: 30px; padding: 0 10px; color: #b45309; border: 1px solid #fde68a; border-radius: 5px; background: #fffbeb; font-size: 12px; font-weight: 500; transition: background .15s ease, border-color .15s ease; }
.diag-toggle:hover { background: #fef3c7; border-color: #fcd34d; }
.diag-toggle svg.rotated { transform: rotate(180deg); transition: transform .15s ease; }
.diag-warnings-drawer { margin: 0 14px 10px; padding: 10px 12px; display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 6px 14px; border: 1px solid #fde68a; border-radius: 6px; background: #fffbeb; }
.diag-warnings-drawer > div { display: flex; align-items: flex-start; gap: 6px; color: #92400e; font-size: 12px; line-height: 1.45; }
.diag-warnings-drawer svg { flex-shrink: 0; margin-top: 2px; color: #d97706; }
.footer-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.secondary-button { min-height: 40px; display: inline-flex; align-items: center; justify-content: center; gap: 6px; padding: 0 16px; color: #1d4ed8; border: 1px solid #bfdbfe; border-radius: 7px; background: #eff6ff; font-size: 12px; font-weight: 600; transition: background .16s ease, border-color .16s ease; }
.secondary-button:hover { background: #dbeafe; border-color: #93c5fd; }
.cloud-asset-links { display: flex; flex-wrap: wrap; gap: 8px; margin: -2px 14px 12px; }
.cloud-asset-links a { display: inline-flex; align-items: center; gap: 5px; padding: 6px 10px; color: #1d4ed8; border: 1px solid #bfdbfe; border-radius: 5px; background: #eff6ff; font-size: 12px; text-decoration: none; }
.cloud-asset-links a:hover { border-color: #93c5fd; background: #dbeafe; }
</style>

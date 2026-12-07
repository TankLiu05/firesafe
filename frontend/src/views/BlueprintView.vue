<script setup lang="ts">
import { computed, defineAsyncComponent, ref } from 'vue'
import {
  AlertTriangle, ArrowRight, Check, CircleCheck, Database, Download, FileCode2,
  FileText, LoaderCircle, UploadCloud,
} from 'lucide-vue-next'
import 'dxf-vuer/style.css'
import CadPlan from '../components/CadPlan.vue'
import SectionTitle from '../components/SectionTitle.vue'
import {
  importedBuildingModel, importedDxfData, importedFileName, importedSavedAt,
  importStorageState, persistImportedDrawing, projectFilePath, projectFileState,
} from '../stores/cad-import'
import type { BuildingModel } from '../types/building-model'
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

const model = computed(() => importedBuildingModel.value)
const dxfData = computed(() => importedDxfData.value)
const previewSegments = computed(() => model.value?.segments.slice(0, 2800) ?? [])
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
  return [
    ['矢量线段', String(stats.segments), '段'], ['图纸图层', String(stats.layers), '层'],
    ['墙体候选', String(stats.walls || stats.segments), '段'], ['门窗构件', String(stats.doors + stats.windows), '处'],
    ['封闭房间', String(model.value?.semantic?.metadata.roomCount ?? 0), '个'], ['文字标注', String(stats.labels), '项'],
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
        nextModel.semantic = await convertDxfToSemanticModel(file)
        stageText.value = 'FloorViz 方案建筑结构识别完成'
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
    await new Promise((resolve) => window.setTimeout(resolve, 180))
    progress.value = 100; status.value = 'done'
    stageText.value = persisted && projectFileState.value === 'saved'
      ? '模型数据与工程 JS 文件已自动更新'
      : persisted ? '模型数据已保存，工程文件暂未更新' : '模型已生成，但浏览器保存失败'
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
      <div><span class="eyebrow"><i></i>步骤 1 / 4</span><h2>建筑图纸解析</h2><p>上传 DXF 或矢量 PDF，在浏览器中提取线段、图层与建筑结构，并生成 Three.js 建筑数据。</p></div>
      <div class="step-chip">流程进度 <b>01</b><span>/ 04</span></div>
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
        <div class="analysis-model">
          <div><FileCode2 :size="17" /><span><b>{{ model?.semantic ? 'dxf-kit + FloorViz 方案' : 'dxf-kit + PDF.js' }}</b><small>{{ model?.semantic ? '二维图纸保真预览 · 三维结构语义识别' : '浏览器本地解析 · 后端不可用时自动降级' }}</small></span></div><em>{{ model ? '数据就绪' : '等待图纸' }}</em>
        </div>
        <div class="storage-card" role="status" aria-atomic="true">
          <div><Database :size="17" /><span><b>浏览器模型仓库</b><small v-if="importStorageState === 'saved'">已保存 · {{ savedTimeText }}</small><small v-else-if="importStorageState === 'saving'">正在持久化数据…</small><small v-else-if="importStorageState === 'error'">保存失败，可重新上传重试</small><small v-else>上传后自动保存</small></span></div>
          <em :class="importStorageState">{{ importStorageState === 'saved' ? '持久化' : importStorageState === 'saving' ? '保存中' : importStorageState === 'error' ? '异常' : '待保存' }}</em>
        </div>
        <div class="storage-card project-file-card" role="status" aria-atomic="true">
          <div><FileCode2 :size="17" /><span><b>工程 JS 模型</b><small v-if="projectFileState === 'saved'">已替换 · {{ projectFilePath }}</small><small v-else-if="projectFileState === 'saving'">正在替换当前模型文件…</small><small v-else-if="projectFileState === 'error'">写入失败，请确认使用 npm run dev 启动</small><small v-else-if="projectFileState === 'unavailable'">生产环境仅保存在浏览器中</small><small v-else>解析后自动替换当前文件</small></span></div>
          <em :class="projectFileState">{{ projectFileState === 'saved' ? '已替换' : projectFileState === 'saving' ? '写入中' : projectFileState === 'error' ? '异常' : '待生成' }}</em>
        </div>
        <button class="export-js-button" :disabled="!model" @click="exportModule"><Download :size="17" />下载 building-model.js</button>
        <button class="sample-dxf-button" :disabled="status === 'loading'" @click="loadSample">没有图纸？加载内置 DXF 示例</button>
      </section>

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
    </div>

    <section class="panel recognition-results">
      <SectionTitle title="结构化识别结果" :subtitle="model ? '解析数据可下载为 JS 模块，也可直接进入三维模型生成' : '上传图纸后自动更新统计信息'" :tag="model ? '解析完成' : '演示数据'" />
      <div class="result-stats">
        <div v-for="item in resultItems" :key="item[0]"><span>{{ item[0] }}</span><b>{{ item[1] }}</b><small>{{ item[2] }}</small></div>
      </div>
      <div class="recognition-footer">
        <div><CircleCheck :size="18" /><span><b>{{ model ? '建筑矢量数据已生成' : '当前展示系统内置样例' }}</b><small>{{ model ? '三维页面将使用本次上传图纸生成建筑结构' : '上传 DXF 或矢量 PDF 后可生成真实 JS 数据' }}</small></span></div>
        <RouterLink to="/building" class="primary-button">打开 3D 建筑模型 <ArrowRight :size="17" /></RouterLink>
      </div>
    </section>
  </div>
</template>

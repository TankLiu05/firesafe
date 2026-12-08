import { ref, shallowRef } from 'vue'
import type { DxfData } from 'dxf-render'
import { createBuilding, getBuilding, saveBuildingPlan, uploadBuildingModel } from '../services/building-api'
import { drawingRepository } from '../services/drawing-repository'
import { isSemanticModelV2, type BuildingModel, type SemanticBuildingModel } from '../types/building-model'
import { createBuildingModule } from '../utils/building-module'

export type CloudSaveState = 'idle' | 'saving' | 'saved' | 'error'

const CLOUD_STORAGE_KEY = 'firesafe-cloud-building'

export const importedBuildingModel = shallowRef<BuildingModel | null>(null)
export const importedDxfData = shallowRef<DxfData | null>(null)
export const importedFileName = ref('')
export const importedSavedAt = ref('')
export const importStorageState = ref<'idle' | 'saving' | 'saved' | 'error'>('idle')

// Server-side asset state (DXF + generated JS model persisted in MinIO).
export const cloudSaveState = ref<CloudSaveState>('idle')
export const cloudSaveError = ref('')
export const cloudBuildingId = ref<number | null>(null)
export const cloudDxfFileName = ref('')
export const cloudModelFileName = ref('')

export async function persistImportedDrawing(model: BuildingModel, previewDxf?: string) {
  importStorageState.value = 'saving'
  try {
    const record = await drawingRepository.save(model, previewDxf)
    importedBuildingModel.value = model
    importedFileName.value = model.source.fileName
    importedSavedAt.value = record.savedAt
    importStorageState.value = 'saved'
    return true
  } catch {
    importStorageState.value = 'error'
    return false
  }
}

export async function persistBuildingToCloud(file: File, model: BuildingModel): Promise<boolean> {
  cloudSaveState.value = 'saving'
  cloudSaveError.value = ''
  try {
    const baseName = model.source.fileName.replace(/\.[^.]+$/, '') || '未命名建筑'
    const created = await createBuilding(
      file,
      baseName,
      `FireSafe 自动保存 · ${model.source.fileType.toUpperCase()} 图纸`,
    )
    const moduleCode = createBuildingModule(model)
    const modelFileName = `${baseName}-model.js`
    const updated = await uploadBuildingModel(created.id, moduleCode, modelFileName)
    if (model.semantic && isSemanticModelV2(model.semantic) && model.semantic.plan) {
      try {
        await saveBuildingPlan(updated.id, model.semantic.plan, model.semantic.source.scaleToMeters)
      } catch (planError) {
        console.warn('二维平面图数据库同步失败：', planError)
      }
    }
    cloudBuildingId.value = updated.id
    cloudDxfFileName.value = updated.dxf_filename
    cloudModelFileName.value = updated.js_filename ?? modelFileName
    cloudSaveState.value = 'saved'
    if (typeof window !== 'undefined') window.localStorage.setItem(CLOUD_STORAGE_KEY, String(updated.id))
    return true
  } catch (error) {
    cloudSaveState.value = 'error'
    cloudSaveError.value = error instanceof Error ? error.message : '服务器保存失败'
    return false
  }
}

async function hydrateCloudBuilding() {
  if (typeof window === 'undefined') return
  const storedId = Number(window.localStorage.getItem(CLOUD_STORAGE_KEY))
  if (!Number.isFinite(storedId) || storedId <= 0) return
  try {
    const record = await getBuilding(storedId)
    cloudBuildingId.value = record.id
    cloudDxfFileName.value = record.dxf_filename
    cloudModelFileName.value = record.js_filename ?? ''
    cloudSaveState.value = 'saved'
  } catch {
    window.localStorage.removeItem(CLOUD_STORAGE_KEY)
  }
}

function resetCloudState() {
  cloudSaveState.value = 'idle'
  cloudSaveError.value = ''
  cloudBuildingId.value = null
  cloudDxfFileName.value = ''
  cloudModelFileName.value = ''
  if (typeof window !== 'undefined') window.localStorage.removeItem(CLOUD_STORAGE_KEY)
}

export async function hydrateImportedDrawing() {
  try {
    const record = await drawingRepository.load()
    if (!record) return
    if (record.model.schema !== 'firesafe-building-model@2') {
      await drawingRepository.clear()
      return
    }
    let previewDxf = record.previewDxf
    const savedSemantic = record.model.semantic as
      | (SemanticBuildingModel & { previewDxf?: string })
      | { semantic: SemanticBuildingModel; previewDxf?: string }
      | undefined
    if (savedSemantic) {
      const { previewDxf: embeddedPreview, ...modelData } = savedSemantic
      previewDxf ??= embeddedPreview
      record.model.semantic = 'semantic' in modelData ? modelData.semantic : modelData
    }
    importedBuildingModel.value = record.model
    importedFileName.value = record.model.source.fileName
    importedSavedAt.value = record.savedAt
    importStorageState.value = 'saved'
    if (previewDxf && record.model.source.fileType === 'dxf') {
      try {
        const { parseDxf } = await import('dxf-render')
        const preview = parseDxf(previewDxf)
        if (preview.entities.length) importedDxfData.value = preview
      } catch {
        // The saved model still has vector geometry for a preview.
      }
    }
  } catch {
    importStorageState.value = 'error'
  }
}

export async function hydrateCloudState() {
  await hydrateCloudBuilding()
}

export async function clearImportedDrawing() {
  await drawingRepository.clear()
  importedBuildingModel.value = null
  importedDxfData.value = null
  importedFileName.value = ''
  importedSavedAt.value = ''
  importStorageState.value = 'idle'
  resetCloudState()
}

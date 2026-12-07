import { ref, shallowRef } from 'vue'
import type { DxfData } from 'dxf-render'
import { createBuilding, getBuilding, uploadBuildingModel } from '../services/building-api'
import { drawingRepository } from '../services/drawing-repository'
import { replaceProjectModelFile } from '../services/project-model-file'
import type { BuildingModel } from '../types/building-model'
import { createBuildingModule } from '../utils/building-module'

export type CloudSaveState = 'idle' | 'saving' | 'saved' | 'error'

const CLOUD_STORAGE_KEY = 'firesafe-cloud-building'

export const importedBuildingModel = shallowRef<BuildingModel | null>(null)
export const importedDxfData = shallowRef<DxfData | null>(null)
export const importedFileName = ref('')
export const importedSavedAt = ref('')
export const importStorageState = ref<'idle' | 'saving' | 'saved' | 'error'>('idle')
export const projectFileState = ref<'idle' | 'saving' | 'saved' | 'unavailable' | 'error'>('idle')
export const projectFilePath = ref('generated/current-building-model.js')

// Server-side asset state (DXF + generated JS model persisted in MinIO).
export const cloudSaveState = ref<CloudSaveState>('idle')
export const cloudSaveError = ref('')
export const cloudBuildingId = ref<number | null>(null)
export const cloudDxfFileName = ref('')
export const cloudModelFileName = ref('')

async function syncProjectModelFile(model: BuildingModel) {
  projectFileState.value = 'saving'
  try {
    projectFilePath.value = await replaceProjectModelFile(model)
    projectFileState.value = 'saved'
  } catch {
    projectFileState.value = import.meta.env.DEV ? 'error' : 'unavailable'
  }
}

export async function persistImportedDrawing(model: BuildingModel) {
  importStorageState.value = 'saving'
  try {
    const record = await drawingRepository.save(model)
    importedBuildingModel.value = model
    importedFileName.value = model.source.fileName
    importedSavedAt.value = record.savedAt
    importStorageState.value = 'saved'
    await syncProjectModelFile(model)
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
    importedBuildingModel.value = record.model
    importedFileName.value = record.model.source.fileName
    importedSavedAt.value = record.savedAt
    importStorageState.value = 'saved'
    void syncProjectModelFile(record.model)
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
  projectFileState.value = 'idle'
  resetCloudState()
}

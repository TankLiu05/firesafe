import { ref, shallowRef } from 'vue'
import type { DxfData } from 'dxf-render'
import { drawingRepository } from '../services/drawing-repository'
import { replaceProjectModelFile } from '../services/project-model-file'
import type { BuildingModel } from '../types/building-model'

export const importedBuildingModel = shallowRef<BuildingModel | null>(null)
export const importedDxfData = shallowRef<DxfData | null>(null)
export const importedFileName = ref('')
export const importedSavedAt = ref('')
export const importStorageState = ref<'idle' | 'saving' | 'saved' | 'error'>('idle')
export const projectFileState = ref<'idle' | 'saving' | 'saved' | 'unavailable' | 'error'>('idle')
export const projectFilePath = ref('generated/current-building-model.js')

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

export async function clearImportedDrawing() {
  await drawingRepository.clear()
  importedBuildingModel.value = null
  importedDxfData.value = null
  importedFileName.value = ''
  importedSavedAt.value = ''
  importStorageState.value = 'idle'
  projectFileState.value = 'idle'
}

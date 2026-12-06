import type { BuildingModel } from '../types/building-model'
import { createBuildingModule } from '../utils/building-module'

export interface StoredDrawing {
  id: 'active-drawing'
  model: BuildingModel
  moduleCode: string
  savedAt: string
}

export interface DrawingRepository {
  save(model: BuildingModel): Promise<StoredDrawing>
  load(): Promise<StoredDrawing | null>
  clear(): Promise<void>
}

const DB_NAME = 'firesafe-model-storage'
const DB_VERSION = 1
const STORE_NAME = 'drawings'

function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION)
    request.onupgradeneeded = () => {
      const database = request.result
      if (!database.objectStoreNames.contains(STORE_NAME)) database.createObjectStore(STORE_NAME, { keyPath: 'id' })
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error ?? new Error('无法打开浏览器模型仓库'))
  })
}

function runTransaction<T>(mode: IDBTransactionMode, operation: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return openDatabase().then((database) => new Promise<T>((resolve, reject) => {
    const transaction = database.transaction(STORE_NAME, mode)
    const request = operation(transaction.objectStore(STORE_NAME))
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error ?? new Error('浏览器模型仓库操作失败'))
    transaction.oncomplete = () => database.close()
    transaction.onerror = () => { database.close(); reject(transaction.error ?? new Error('浏览器模型仓库事务失败')) }
  }))
}

export const drawingRepository: DrawingRepository = {
  async save(model) {
    const record: StoredDrawing = {
      id: 'active-drawing',
      model,
      moduleCode: createBuildingModule(model),
      savedAt: new Date().toISOString(),
    }
    await runTransaction('readwrite', (store) => store.put(record))
    return record
  },
  async load() {
    const record = await runTransaction<StoredDrawing | undefined>('readonly', (store) => store.get('active-drawing'))
    return record ?? null
  },
  async clear() {
    await runTransaction('readwrite', (store) => store.delete('active-drawing'))
  },
}

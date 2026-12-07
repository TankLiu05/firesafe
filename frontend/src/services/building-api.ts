import { API_BASE_URL } from './api-base'

export interface BuildingRecord {
  id: number
  name: string
  description: string | null
  dxf_filename: string
  dxf_object_key: string
  js_filename: string | null
  js_object_key: string | null
  created_at: string
  updated_at: string
}

async function readError(response: Response, fallback: string): Promise<string> {
  try {
    const payload = await response.json() as { detail?: string }
    if (payload.detail) return payload.detail
  } catch {
    // Keep the fallback message when the backend did not return JSON.
  }
  return fallback
}

export async function createBuilding(file: File, name: string, description?: string): Promise<BuildingRecord> {
  const body = new FormData()
  body.append('name', name)
  if (description) body.append('description', description)
  body.append('dxf_file', file, file.name)
  const response = await fetch(`${API_BASE_URL}/buildings`, { method: 'POST', body })
  if (!response.ok) throw new Error(await readError(response, `建筑保存失败（HTTP ${response.status}）`))
  return response.json() as Promise<BuildingRecord>
}

export async function uploadBuildingModel(
  buildingId: number,
  moduleCode: string,
  fileName: string,
): Promise<BuildingRecord> {
  const body = new FormData()
  body.append('model_file', new Blob([moduleCode], { type: 'application/javascript' }), fileName)
  const response = await fetch(`${API_BASE_URL}/buildings/${buildingId}/model`, { method: 'POST', body })
  if (!response.ok) throw new Error(await readError(response, `模型上传失败（HTTP ${response.status}）`))
  return response.json() as Promise<BuildingRecord>
}

export async function listBuildings(skip = 0, limit = 50): Promise<BuildingRecord[]> {
  const response = await fetch(`${API_BASE_URL}/buildings?skip=${skip}&limit=${limit}`)
  if (!response.ok) throw new Error(await readError(response, `建筑列表获取失败（HTTP ${response.status}）`))
  return response.json() as Promise<BuildingRecord[]>
}

export async function getBuilding(buildingId: number): Promise<BuildingRecord> {
  const response = await fetch(`${API_BASE_URL}/buildings/${buildingId}`)
  if (!response.ok) throw new Error(await readError(response, `建筑信息获取失败（HTTP ${response.status}）`))
  return response.json() as Promise<BuildingRecord>
}

export async function deleteBuilding(buildingId: number): Promise<void> {
  const response = await fetch(`${API_BASE_URL}/buildings/${buildingId}`, { method: 'DELETE' })
  if (!response.ok) throw new Error(await readError(response, `建筑删除失败（HTTP ${response.status}）`))
}

export const buildingDxfUrl = (buildingId: number): string => `${API_BASE_URL}/buildings/${buildingId}/dxf`

export const buildingModelUrl = (buildingId: number): string => `${API_BASE_URL}/buildings/${buildingId}/model`

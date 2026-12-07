import type { SemanticBuildingModel } from '../types/building-model'

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api').replace(/\/$/, '')

export async function convertDxfToSemanticModel(file: File): Promise<SemanticBuildingModel> {
  const body = new FormData()
  body.append('file', file, file.name)
  const response = await fetch(`${API_BASE_URL}/conversion/dxf`, { method: 'POST', body })
  if (!response.ok) {
    let message = `三维结构识别失败（HTTP ${response.status}）`
    try {
      const payload = await response.json() as { detail?: string }
      if (payload.detail) message = payload.detail
    } catch {
      // Keep the HTTP status message when the backend did not return JSON.
    }
    throw new Error(message)
  }
  return response.json() as Promise<SemanticBuildingModel>
}

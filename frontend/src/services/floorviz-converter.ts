import type { SemanticBuildingModel } from '../types/building-model'
import { API_BASE_URL } from './api-base'

export interface ConversionOptions {
  /** 1 drawing unit = X metres. Leave undefined to let the backend resolve it. */
  scale?: number
  autoScale?: boolean
  wallHeight?: number
  wallThickness?: number
}

function buildQuery(options: ConversionOptions): string {
  const params = new URLSearchParams()
  if (options.scale !== undefined && Number.isFinite(options.scale) && options.scale > 0) {
    params.set('scale', String(options.scale))
  }
  if (options.autoScale !== undefined) params.set('auto_scale', String(options.autoScale))
  if (options.wallHeight !== undefined) params.set('wall_height', String(options.wallHeight))
  if (options.wallThickness !== undefined) params.set('wall_thickness', String(options.wallThickness))
  const query = params.toString()
  return query ? `?${query}` : ''
}

export async function convertDxfToSemanticModel(
  file: File,
  options: ConversionOptions = {},
): Promise<{ semantic: SemanticBuildingModel; previewDxf?: string }> {
  const body = new FormData()
  body.append('file', file, file.name)
  const response = await fetch(`${API_BASE_URL}/conversion/dxf${buildQuery(options)}`, {
    method: 'POST',
    body,
  })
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
  const { previewDxf, ...semantic } = await response.json() as SemanticBuildingModel & { previewDxf?: string }
  return { semantic, previewDxf }
}

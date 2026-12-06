import type { BuildingModel } from '../types/building-model'
import { createBuildingModule } from '../utils/building-module'

export async function replaceProjectModelFile(model: BuildingModel): Promise<string> {
  const response = await fetch('/__firesafe/save-model', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model, moduleCode: createBuildingModule(model) }),
  })
  if (!response.ok) throw new Error('当前运行环境不支持写入工程模型文件')
  const result = await response.json() as { path: string }
  return result.path
}

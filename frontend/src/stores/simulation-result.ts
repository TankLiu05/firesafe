import { ref, shallowRef } from 'vue'
import type { SimulationRunResponse } from '../services/simulation-api'

export type SimulationMode = '2d' | '3d'

export const latestSimulationResult = shallowRef<SimulationRunResponse | null>(null)
export const latestSimulationBuildingName = ref('')
export const latestSimulationTimestamp = ref('')
export const latestSimulationMode = ref<SimulationMode>('2d')

export function recordSimulationResult(
  result: SimulationRunResponse,
  buildingName: string,
  mode: SimulationMode = '2d',
): void {
  latestSimulationResult.value = result
  latestSimulationBuildingName.value = buildingName
  latestSimulationMode.value = mode
  latestSimulationTimestamp.value = new Date().toLocaleString('zh-CN', { hour12: false })
}

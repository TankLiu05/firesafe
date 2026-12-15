import { ref, shallowRef } from 'vue'
import type { SimulationRunResponse } from '../services/simulation-api'

export const latestSimulationResult = shallowRef<SimulationRunResponse | null>(null)
export const latestSimulationBuildingName = ref('')
export const latestSimulationTimestamp = ref('')

export function recordSimulationResult(result: SimulationRunResponse, buildingName: string): void {
  latestSimulationResult.value = result
  latestSimulationBuildingName.value = buildingName
  latestSimulationTimestamp.value = new Date().toLocaleString('zh-CN', { hour12: false })
}

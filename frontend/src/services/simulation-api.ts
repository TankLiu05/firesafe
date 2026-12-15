import { API_BASE_URL } from './api-base'
import type { PlanCombustibleZone, PlanData, SemanticBox } from '../types/building-model'

export interface SimOccupantItem {
  id: string
  x: number
  z: number
  profile: 'adult' | 'slow'
  source: 'auto' | 'manual'
  room_id?: number | null
}

export interface SimRoomBreakdown {
  room_id: number
  label: string
  area: number
  count: number
}

export interface OccupantGenerateResponse {
  occupants: SimOccupantItem[]
  room_breakdown: SimRoomBreakdown[]
  recommended_total: number
}

export interface SimBurningDoor {
  id: string
  material: 'wood' | 'fire_door' | string
  progress: number
  burnedThrough: boolean
}

export interface SimFrame {
  t: number
  hrrKw: number
  fireRadiusM: number
  smokeRadiusM: number
  fireAreaM2: number
  smokeAreaM2: number
  evacuatedCount: number
  exposedCount: number
  trappedCount: number
  blockedDoors: string[]
  burningDoors?: SimBurningDoor[]
  ignitedZones?: string[]
  fireCells: Array<[number, number, number]>
  smokeCells: Array<[number, number, number]>
  agents: Array<[string, number, number, number, number?, number?]>
  flowVectors?: Array<[number, number, number, number]>
}

export interface SimEventItem {
  t: number
  kind: 'alarm' | 'fire' | 'block' | 'window' | 'done' | 'warn' | 'combustible' | 'door_burn' | 'burn_through' | 'reroute'
  title: string
  detail: string
}

export interface SimExitStat {
  id: string
  kind: string
  count: number
  blocked: boolean
  doorMaterial?: string
  burnedThrough?: boolean
}

export interface SimulationRunResponse {
  schema: string
  computeMs: number
  fireOrigin: { x: number; z: number; roomId: number | null; roomLabel: string }
  intensity: '较小' | '中等' | '猛烈'
  intensityLabel: string
  cellSize: number
  totalPeople: number
  evacuatedTotal: number
  trappedTotal: number
  evacuationRate: number
  durationSeconds: number
  score: number
  peakHrrKw: number
  maxFedPct?: number
  reroutedCount?: number
  ignitedZoneCount?: number
  burnedThroughDoorCount?: number
  frames: SimFrame[]
  flowVectors: Array<[number, number, number, number]>
  densityHotspots: Array<[number, number, number]>
  exitBreakdown: SimExitStat[]
  events: SimEventItem[]
}

async function readError(response: Response, fallback: string): Promise<string> {
  try {
    const data = await response.json() as { detail?: string }
    if (data.detail) return data.detail
  } catch {
    // keep fallback
  }
  return fallback
}

export async function generateSimulationOccupants(payload: {
  building_id?: number | null
  plan?: PlanData
  furniture?: SemanticBox[]
  combustibles?: PlanCombustibleZone[]
  total_people: number
  seed: number
  slow_ratio: number
  fire_x?: number | null
  fire_z?: number | null
  manual_occupants?: SimOccupantItem[]
}): Promise<OccupantGenerateResponse> {
  const response = await fetch(`${API_BASE_URL}/simulation/occupants`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) throw new Error(await readError(response, `人员生成失败（HTTP ${response.status}）`))
  return response.json() as Promise<OccupantGenerateResponse>
}

export async function runSimulation2D(payload: {
  building_id?: number | null
  plan?: PlanData
  furniture?: SemanticBox[]
  combustibles?: PlanCombustibleZone[]
  fire_x: number
  fire_z: number
  intensity: '较小' | '中等' | '猛烈'
  total_people: number
  seed: number
  slow_ratio: number
  occupants_override?: SimOccupantItem[]
  manual_occupants?: SimOccupantItem[]
  blocked_door_ids?: string[]
  escapable_window_ids?: string[]
  max_seconds?: number
}): Promise<SimulationRunResponse> {
  const response = await fetch(`${API_BASE_URL}/simulation/run`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) throw new Error(await readError(response, `疏散推演请求失败（HTTP ${response.status}）`))
  return response.json() as Promise<SimulationRunResponse>
}

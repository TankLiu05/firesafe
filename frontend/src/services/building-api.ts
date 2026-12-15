import type { DoorRole, PlanData } from '../types/building-model'
import { API_BASE_URL } from './api-base'

export interface BuildingPlanRecord {
  id: number
  building_id: number
  floor_index: number
  floor_name: string
  schema_version: string
  scale_to_meters: number
  wall_count: number
  room_count: number
  door_count: number
  exit_count: number
  stair_count: number
  elevator_count: number
  window_count?: number
  escapable_window_count?: number
  combustible_count?: number
  reviewed_door_count: number
  reviewed_wall_count?: number
  plan: PlanData
  created_at: string
  updated_at: string
}

export interface BuildingExitsPayload {
  building_id: number
  floor_index: number
  floor_name: string
  scale_to_meters: number
  bounds: { minX: number; maxX: number; minZ: number; maxZ: number }
  exit_count: number
  reviewed_door_count: number
  reviewed_wall_count?: number
  total_door_count: number
  escapable_window_count?: number
  combustible_count?: number
  wall_count?: number
  exits: Array<{
    door_code: string
    door_role: DoorRole
    x: number
    z: number
    width: number
    height: number
    rotation_y: number
    status: 'auto' | 'confirmed' | 'modified'
    stair_code: string | null
    primary_room_code: number | null
    connected_room_codes: number[]
    review_note: string | null
  }>
  evacuation_stairs: Array<{
    facility_code: string
    x: number
    z: number
    width: number
    depth: number
    height: number
    rotation_y: number
    usable_for_fire_escape: boolean
  }>
  forbidden_elevators: Array<{
    facility_code: string
    x: number
    z: number
    width: number
    depth: number
    height: number
    rotation_y: number
    usable_for_fire_escape: boolean
  }>
  rooms: Array<{
    room_code: number
    label: string
    area: number
    centroid_x: number
    centroid_z: number
    door_ids: string[]
  }>
  escapable_windows?: Array<{
    window_code: string
    x: number
    z: number
    width: number
    height: number
    sill_height: number
    rotation_y: number
    is_exterior: boolean
    escape_eligible: boolean
    usable_for_escape: boolean
    status: string
  }>
  combustibles?: Array<{
    zone_code: string
    tag: string
    label: string
    x: number
    z: number
    width: number
    depth: number
    is_obstacle: boolean
    fire_boost: number
    smoke_boost: number
    room_code: number | null
    source: string
  }>
  walls?: Array<{
    wall_code: string
    start_x: number
    start_z: number
    end_x: number
    end_z: number
    thickness: number
    height: number
    is_outer: boolean
    wall_material: string
    source: string
    status: string
  }>
}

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

export async function saveBuildingPlan(
  buildingId: number,
  plan: PlanData,
  scaleToMeters = 1.0,
  floorIndex = 1,
  floorName = '首层',
): Promise<BuildingPlanRecord> {
  const response = await fetch(`${API_BASE_URL}/buildings/${buildingId}/plan`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      floor_index: floorIndex,
      floor_name: floorName,
      scale_to_meters: scaleToMeters,
      plan,
    }),
  })
  if (!response.ok) throw new Error(await readError(response, `二维平面图同步失败（HTTP ${response.status}）`))
  return response.json() as Promise<BuildingPlanRecord>
}

export async function getBuildingPlan(buildingId: number, floorIndex = 1): Promise<BuildingPlanRecord> {
  const response = await fetch(`${API_BASE_URL}/buildings/${buildingId}/plan?floor_index=${floorIndex}`)
  if (!response.ok) throw new Error(await readError(response, `二维平面图读取失败（HTTP ${response.status}）`))
  return response.json() as Promise<BuildingPlanRecord>
}

export async function getBuildingExits(buildingId: number, floorIndex = 1): Promise<BuildingExitsPayload> {
  const response = await fetch(`${API_BASE_URL}/buildings/${buildingId}/exits?floor_index=${floorIndex}`)
  if (!response.ok) throw new Error(await readError(response, `疏散出口定位数据读取失败（HTTP ${response.status}）`))
  return response.json() as Promise<BuildingExitsPayload>
}

export type DrawingSource = 'dxf' | 'pdf'

export interface Point2D {
  x: number
  y: number
}

export interface DrawingSegment {
  id: string
  start: Point2D
  end: Point2D
  layer: string
  entityType: string
  kind: 'wall' | 'door' | 'window' | 'exit' | 'device' | 'vector'
}

export interface BuildingModelStats {
  segments: number
  walls: number
  doors: number
  windows: number
  exits: number
  devices: number
  layers: number
  labels: number
}

export interface SemanticBox {
  type: 'wall' | 'door' | 'window' | 'furniture'
  position: { x: number; y: number; z: number }
  dimensions: { width: number; height: number; depth: number }
  rotationY: number
  confidence?: number
  paired?: boolean
  sillHeight?: number
}

export interface SemanticLeaf {
  position: { x: number; y: number; z: number }
  dimensions: { width: number; height: number; depth: number }
  rotationY: number
}

export interface SemanticDoor extends SemanticBox {
  type: 'door'
  isExit?: boolean
  source?: string
  swingSide?: string
  leaf?: SemanticLeaf
}

export interface SemanticWindow extends SemanticBox {
  type: 'window'
  sillHeight?: number
  source?: string
  pieces?: string[]
}

export interface SemanticFloor {
  type: 'floor'
  position: { x: number; y: number; z: number }
  dimensions: { width: number; depth: number }
  area?: number
  inset?: number
}

export interface SemanticRoom {
  id: number
  label: string
  area: number
  grossArea?: number
  centroid: { x: number; z: number }
  polygon: Array<{ x: number; z: number }>
}

export type ScaleSource = 'manual' | 'units' | 'inferred' | 'default'

export interface SemanticModelMetadata {
  sourceSegments: number
  wallCenterlines: number
  wallBoxes: number
  pairedWalls: number
  doorCount: number
  windowCount: number
  furnitureCount?: number
  roomCount: number
  floorCount?: number
  junctionSplits?: number
  extendedWalls?: number
  wallHeight?: number
  wallThickness?: number
}

export interface SemanticBuildingModelV1 {
  schema: 'firesafe-semantic-model@1'
  engine: string
  source: { fileName: string; scaleToMeters: number; scaleSource?: ScaleSource }
  bounds: { minX: number; maxX: number; minZ: number; maxZ: number }
  walls: SemanticBox[]
  doors: SemanticBox[]
  windows: SemanticBox[]
  furniture?: SemanticBox[]
  rooms: SemanticRoom[]
  metadata: SemanticModelMetadata
  warnings: string[]
}

export interface SemanticBuildingModelV2 {
  schema: 'firesafe-semantic-model@2'
  engine: string
  source: { fileName: string; scaleToMeters: number; scaleSource?: ScaleSource }
  bounds: { minX: number; maxX: number; minZ: number; maxZ: number }
  walls: SemanticBox[]
  doors: SemanticDoor[]
  windows: SemanticWindow[]
  furniture?: SemanticBox[]
  rooms: SemanticRoom[]
  floors: SemanticFloor[]
  devices?: unknown[]
  metadata: SemanticModelMetadata
  warnings: string[]
  processingTimeMs?: number
}

export type SemanticBuildingModel = SemanticBuildingModelV1 | SemanticBuildingModelV2

export const isSemanticModelV2 = (
  semantic: SemanticBuildingModel | null | undefined,
): semantic is SemanticBuildingModelV2 =>
  Boolean(semantic && 'floors' in semantic && Array.isArray((semantic as SemanticBuildingModelV2).floors))

export const isSemanticDoor = (box: SemanticBox): box is SemanticDoor => box.type === 'door'

export interface BuildingModel {
  schema: 'firesafe-building-model@2'
  source: {
    fileName: string
    fileType: DrawingSource
    generatedAt: string
    page?: number
  }
  canvas: {
    width: number
    height: number
    units: 'drawing-unit'
  }
  segments: DrawingSegment[]
  labels: Array<{ text: string; x: number; y: number; layer: string }>
  stats: BuildingModelStats
  semantic?: SemanticBuildingModel
}

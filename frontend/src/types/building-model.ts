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

export interface SemanticRoom {
  id: number
  label: string
  area: number
  centroid: { x: number; z: number }
  polygon: Array<{ x: number; z: number }>
}

export interface SemanticBuildingModel {
  schema: 'firesafe-semantic-model@1'
  engine: 'floorviz-style'
  source: { fileName: string; scaleToMeters: number }
  bounds: { minX: number; maxX: number; minZ: number; maxZ: number }
  walls: SemanticBox[]
  doors: SemanticBox[]
  windows: SemanticBox[]
  furniture?: SemanticBox[]
  rooms: SemanticRoom[]
  metadata: {
    sourceSegments: number
    wallCenterlines: number
    wallBoxes: number
    pairedWalls: number
    doorCount: number
    windowCount: number
    furnitureCount?: number
    roomCount: number
  }
  warnings: string[]
}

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

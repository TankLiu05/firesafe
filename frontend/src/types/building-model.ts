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
}

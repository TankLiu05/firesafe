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
  isOuter?: boolean
  disabled?: boolean
  recognition?: {
    method?: string
    layer?: string
    sourceHandle?: string | null
    heightSource?: string
  }
}

export interface SemanticLeaf {
  position: { x: number; y: number; z: number }
  dimensions: { width: number; height: number; depth: number }
  rotationY: number
}

export type DoorRole = 'stair_exit' | 'room_door' | 'building_exit' | 'elevator_door' | 'passage'

export interface SemanticDoor extends SemanticBox {
  type: 'door'
  isExit?: boolean
  doorRole?: DoorRole
  attached?: boolean
  source?: string
  sourceHandle?: string | null
  wallMatch?: string | null
  wallHandle?: string | null
  swingSide?: string
  doorMotion?: 'swing' | 'sliding' | 'unknown'
  leaf?: SemanticLeaf
}

export interface SemanticWindow extends SemanticBox {
  type: 'window'
  sillHeight?: number
  attached?: boolean
  source?: string
  sourceHandle?: string | null
  wallMatch?: string | null
  wallHandle?: string | null
  pieces?: string[]
}

export interface SemanticElevator {
  type: 'elevator'
  position: { x: number; y: number; z: number }
  dimensions: { width: number; height: number; depth: number }
  rotationY: number
  hasCrossSymbol?: boolean
  hasCounterweight?: boolean
  usableForFireEscape?: boolean
  layer?: string
}

export interface SemanticStair {
  type: 'stair'
  position: { x: number; y: number; z: number }
  dimensions: { width: number; height: number; depth: number }
  rotationY: number
  flights: number
  stepsFirst: number
  stepsSecond: number
  landingDepth: number
  treadDepth: number
  riserHeight?: number
  flightWidth?: number
  wellGap?: number
  directionFlag?: number
  usableForFireEscape?: boolean
  source?: string
  sourceHandle?: string | null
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
  elevatorCount?: number
  stairCount?: number
  furnitureCount?: number
  roomCount: number
  floorCount?: number
  junctionSplits?: number
  extendedWalls?: number
  wallHeight?: number
  wallThickness?: number
}

export interface PlanPoint {
  x: number
  z: number
}

export type WallMaterial = 'masonry' | 'fire_wall' | 'partition'

export type WallReviewStatus = 'auto' | 'confirmed' | 'modified' | 'disabled'

export interface PlanWallElement {
  id: string
  edgeId: string
  start?: PlanPoint
  end?: PlanPoint
  polygon: PlanPoint[]
  thickness: number
  height?: number
  isOuter: boolean
  wallMaterial?: WallMaterial
  confidence: number
  method?: string
  source: 'auto' | 'manual'
  disabled?: boolean
  status?: WallReviewStatus
  reviewNote?: string
}

export type DoorMaterial = 'wood' | 'fire_door'

export type CombustibleTag =
  | 'sofa_bed'
  | 'wood_cabinet'
  | 'elec_rack'
  | 'storage_pile'
  | 'kitchen_hazard'
  | 'non_combustible'

export interface PlanCombustibleZone {
  id: string
  tag: CombustibleTag
  label: string
  x: number
  z: number
  width: number
  depth: number
  isObstacle: boolean
  fireBoost: number
  smokeBoost: number
  roomId?: number | null
  source?: 'manual_box' | 'sim_quick'
}

export interface PlanDoorElement {
  id: string
  x: number
  z: number
  width: number
  height: number
  rotationY: number
  isExit: boolean
  doorRole?: DoorRole
  autoRole?: DoorRole
  doorMaterial?: DoorMaterial
  fireRatingSeconds?: number
  connectedRoomIds?: number[]
  primaryRoomId?: number | null
  stairId?: string | null
  elevatorId?: string | null
  reviewNote?: string
  source: 'auto' | 'manual'
  detector?: string
  doorMotion?: SemanticDoor['doorMotion']
  sourceHandle?: string | null
  wallHandle?: string | null
  wallMatch?: string | null
  disabled?: boolean
  status: 'auto' | 'confirmed' | 'modified' | 'disabled'
}

export interface PlanWindowElement {
  id: string
  x: number
  z: number
  width: number
  height?: number
  sillHeight?: number
  rotationY: number
  isExterior?: boolean
  escapeEligible?: boolean
  ineligibleReason?: string | null
  usableForEscape?: boolean
  sourceHandle?: string | null
  wallHandle?: string | null
  wallMatch?: string | null
  source: 'auto' | 'manual'
  status: 'auto' | 'confirmed' | 'modified'
}

export interface PlanElevatorElement {
  id: string
  x: number
  z: number
  width: number
  depth: number
  height?: number
  rotationY: number
  hasCrossSymbol?: boolean
  hasCounterweight?: boolean
  usableForFireEscape?: boolean
  source: 'auto' | 'manual'
  status: 'auto' | 'confirmed' | 'modified'
}

export interface PlanStairElement {
  id: string
  x: number
  z: number
  width: number
  depth: number
  height?: number
  rotationY: number
  flights: number
  stepsFirst: number
  stepsSecond: number
  landingDepth: number
  treadDepth: number
  wellGap?: number
  usableForFireEscape?: boolean
  source: 'auto' | 'manual' | 'tianzheng' | 'layer'
  status: 'auto' | 'confirmed' | 'modified'
}

export interface PlanRoomElement {
  id?: number
  label: string
  area?: number
  polygon: PlanPoint[]
  centroid?: { x: number; z: number }
  doorIds?: string[]
}

export interface PlanNode {
  id: string
  x: number
  z: number
  degree: number
  kind: string
}

export interface PlanEdge {
  id: string
  from: string
  to: string
  thickness: number
  height: number
  confidence: number
  paired: boolean
  isOuter: boolean
  source: 'auto' | 'manual'
  start: PlanPoint
  end: PlanPoint
}

export interface PlanOpening {
  id: string
  from: string
  to: string
  width: number
  midpoint: PlanPoint
  source: 'auto' | 'manual'
  kind: string
}

export interface PlanGraph {
  nodes: PlanNode[]
  edges: PlanEdge[]
  openings: PlanOpening[]
  stats: {
    wallCount: number
    nodeCount: number
    openingCount: number
    components: number
    stairExitCount?: number
    roomDoorCount?: number
    buildingExitCount?: number
    elevatorDoorCount?: number
    passageDoorCount?: number
    reviewedDoorCount?: number
    reviewedWallCount?: number
    escapableWindowCount?: number
    combustibleCount?: number
  }
}

export interface PlanData {
  schema: 'firesafe-plan@1'
  unit: string
  floorLevel?: number
  bounds: { minX: number; maxX: number; minZ: number; maxZ: number }
  tolerance?: number
  walls: PlanWallElement[]
  wallPolygons: PlanPoint[][]
  doors: PlanDoorElement[]
  windows: PlanWindowElement[]
  elevators?: PlanElevatorElement[]
  stairs?: PlanStairElement[]
  combustibles?: PlanCombustibleZone[]
  rooms: PlanRoomElement[]
  graph: PlanGraph
  warnings: string[]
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
  elevators?: SemanticElevator[]
  stairs?: SemanticStair[]
  furniture?: SemanticBox[]
  rooms: SemanticRoom[]
  floors: SemanticFloor[]
  devices?: unknown[]
  plan?: PlanData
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
    rawBounds?: {
      minX: number
      maxX: number
      minY: number
      maxY: number
      scale: number
    }
  }
  segments: DrawingSegment[]
  labels: Array<{ text: string; x: number; y: number; layer: string }>
  stats: BuildingModelStats
  semantic?: SemanticBuildingModel
}

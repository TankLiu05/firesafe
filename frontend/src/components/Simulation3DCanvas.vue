<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js'
import type { SimFrame, SimOccupantItem } from '../services/simulation-api'
import { agentPose } from '../services/simulation-playback'
import type {
  BuildingModel,
  PlanCombustibleZone,
  PlanPoint,
  PlanWindowElement,
  SemanticBox,
  SemanticBuildingModelV2,
  SemanticWindow,
} from '../types/building-model'
import { isSemanticModelV2 } from '../types/building-model'
import { buildCombustible3DParts, clusterSemanticFurniture } from '../utils/furniture-cluster'
import { evaluateWindowEscape } from '../utils/window-eligibility'

export type Furniture3DMode = 'combustibles' | 'clustered' | 'raw' | 'none'
export type Sim3DToolMode = 'inspect' | 'fire' | 'add-person' | 'block-door' | 'toggle-window'

interface BoxLike {
  position: { x: number; y: number; z: number }
  dimensions: { width: number; height: number; depth: number }
  rotationY: number
}

interface DoorVisualEntry {
  pivot: THREE.Group
  mesh: THREE.Mesh
  mat: THREE.MeshStandardMaterial
  burnBarBg: THREE.Mesh
  burnBar: THREE.Mesh
  burnMat: THREE.MeshBasicMaterial
  isExit: boolean
  isElevator: boolean
  disabled: boolean
  x: number
  z: number
  sliding: boolean
  baseYaw: number
  currentSwing: number
  targetSwing: number
  baseHeight: number
}

interface WindowVisualEntry {
  glassMesh: THREE.Mesh
  glassMat: THREE.MeshPhysicalMaterial
  frameMesh: THREE.Mesh | null
  frameMat: THREE.MeshStandardMaterial
  beaconMesh: THREE.Mesh | null
  eligible: boolean
  baseEscapable: boolean
  x: number
  z: number
}

const props = withDefaults(defineProps<{
  model: BuildingModel | null
  workbenchMode?: 'drill' | 'inspect'
  toolMode?: Sim3DToolMode
  furnitureMode?: Furniture3DMode
  cutawayWalls?: boolean
  wallOpacity?: number
  highlightWindows?: boolean
  showGrid?: boolean
  showSmoke?: boolean
  showFlow?: boolean
  followSelectedAgent?: boolean
  selectedWindowId?: string | null
  selectedZoneId?: string | null
  selectedDoorId?: string | null
  selectedAgentId?: string | null
  fireOrigin?: PlanPoint | null
  occupants?: SimOccupantItem[]
  blockedDoorIds?: string[]
  escapableWindowIds?: string[]
  frames?: SimFrame[]
  currentFrameIndex?: number
  currentFrame?: SimFrame | null
  nextFrame?: SimFrame | null
  interpAlpha?: number
  flowVectors?: Array<[number, number, number, number]>
}>(), {
  workbenchMode: 'drill',
  toolMode: 'inspect',
  furnitureMode: 'combustibles',
  cutawayWalls: true,
  wallOpacity: 0.84,
  highlightWindows: true,
  showGrid: true,
  showSmoke: true,
  showFlow: false,
  followSelectedAgent: false,
  selectedWindowId: null,
  selectedZoneId: null,
  selectedDoorId: null,
  selectedAgentId: null,
  fireOrigin: null,
  occupants: () => [],
  blockedDoorIds: () => [],
  escapableWindowIds: () => [],
  frames: () => [],
  currentFrameIndex: 0,
  currentFrame: null,
  nextFrame: null,
  interpAlpha: 0,
  flowVectors: () => [],
})

const emit = defineEmits<{
  (event: 'select-window', windowId: string | null): void
  (event: 'select-zone', zoneId: string | null): void
  (event: 'select-door', doorId: string | null): void
  (event: 'select-agent', agentId: string | null): void
  (event: 'set-fire', pt: PlanPoint): void
  (event: 'add-person', pt: PlanPoint): void
  (event: 'toggle-door', doorId: string): void
  (event: 'toggle-window', windowId: string): void
  (event: 'hover-point', pt: PlanPoint | null): void
  (event: 'stats-update', payload: { clusteredCount: number; rawCount: number; combustibleCount: number }): void
}>()

const host = ref<HTMLDivElement>()
const SCENE_BG = 0x071525
const Y_AXIS = new THREE.Vector3(0, 1, 0)

const MAX_FIRE_CELLS = 1400
const MAX_SMOKE_CELLS = 1800
const MAX_AGENTS = 300
const MAX_FLOW = 600

let renderer: THREE.WebGLRenderer | undefined
let scene: THREE.Scene | undefined
let camera: THREE.PerspectiveCamera | undefined
let controls: OrbitControls | undefined
let gridHelper: THREE.GridHelper | null = null
let structureRoot: THREE.Group | null = null
let simRoot: THREE.Group | null = null
let floorHitPlane: THREE.Mesh | null = null

let structureCenter = new THREE.Vector3(0, 0, 0)
let defaultCameraBounds: THREE.Box3 | null = null
let resizeObserver: ResizeObserver | undefined
let animFrame = 0

// Visual lookup maps for fast in-place style updates
const doorVisualMap = new Map<string, DoorVisualEntry>()
const windowVisualMap = new Map<string, WindowVisualEntry>()
const zoneMeshMap = new Map<string, THREE.Mesh[]>()
const interactiveMeshes: THREE.Object3D[] = []

// Dynamic simulation Three.js objects
let fireOuterInst: THREE.InstancedMesh | null = null
let fireCoreInst: THREE.InstancedMesh | null = null
let smokeInst: THREE.InstancedMesh | null = null
let agentTorsoInst: THREE.InstancedMesh | null = null
let agentHeadInst: THREE.InstancedMesh | null = null
let agentRingInst: THREE.InstancedMesh | null = null
let flowInst: THREE.InstancedMesh | null = null
let fireOriginGroup: THREE.Group | null = null
let fireOriginRing: THREE.Mesh | null = null
let fireHeatRing: THREE.Mesh | null = null
let fireOriginSpire: THREE.Mesh | null = null
let fireLight: THREE.PointLight | null = null
let reticleGroup: THREE.Group | null = null
let reticleRing: THREE.Mesh | null = null
let agentTrailLine: THREE.Line | null = null

let renderedAgentIds: string[] = []
let activeAgentFollowPos: { x: number; z: number } | null = null
let lastFollowAgentId: string | null = null
let cachedFireCells: Array<[number, number, number]> = []
let cachedSmokeCells: Array<[number, number, number]> = []
let cachedCellSize = 0.34
let cachedSmokeAltitude = 1.24

const raycaster = new THREE.Raycaster()
let downClient = { x: 0, y: 0 }
const tmpDummy = new THREE.Object3D()
const tmpColor = new THREE.Color()

const semantic = computed<SemanticBuildingModelV2 | null>(() => {
  const s = props.model?.semantic
  return s && isSemanticModelV2(s) ? s : null
})

const clusteredFurniture = computed(() => {
  const raw = semantic.value?.furniture ?? []
  return clusterSemanticFurniture(raw)
})

const boxMatrix = (box: BoxLike): THREE.Matrix4 => new THREE.Matrix4().compose(
  new THREE.Vector3(box.position.x, box.position.y, box.position.z),
  new THREE.Quaternion().setFromAxisAngle(Y_AXIS, box.rotationY),
  new THREE.Vector3(1, 1, 1),
)

const boxGeometry = (box: BoxLike): THREE.BufferGeometry => new THREE.BoxGeometry(
  Math.max(0.02, box.dimensions.width),
  Math.max(0.02, box.dimensions.height),
  Math.max(0.02, box.dimensions.depth),
).applyMatrix4(boxMatrix(box))

const mergeBoxes = (boxes: BoxLike[], material: THREE.Material, castShadow = true): THREE.Mesh | null => {
  if (!boxes.length) return null
  const geometries = boxes.map(boxGeometry)
  const merged = mergeGeometries(geometries, false)
  geometries.forEach((g) => g.dispose())
  if (!merged) return null
  merged.computeBoundingSphere()
  const mesh = new THREE.Mesh(merged, material)
  mesh.castShadow = castShadow
  mesh.receiveShadow = true
  return mesh
}

const disposeObject = (obj: THREE.Object3D): void => {
  obj.traverse((child) => {
    if (child instanceof THREE.Mesh || child instanceof THREE.InstancedMesh) {
      child.geometry.dispose()
      const mat = child.material
      if (Array.isArray(mat)) mat.forEach((m) => m.dispose())
      else mat.dispose()
    } else if (child instanceof THREE.LineSegments || child instanceof THREE.Line) {
      child.geometry.dispose()
      if (child.material instanceof THREE.Material) child.material.dispose()
    }
  })
}

const isOuterWall = (box: SemanticBox, bounds: SemanticBuildingModelV2['bounds']): boolean => {
  if (typeof box.isOuter === 'boolean') return box.isOuter
  const margin = Math.max(box.dimensions.depth, 0.5)
  return Math.min(
    Math.abs(box.position.x - bounds.minX),
    Math.abs(box.position.x - bounds.maxX),
    Math.abs(box.position.z - bounds.minZ),
    Math.abs(box.position.z - bounds.maxZ),
  ) <= margin
}

const fitCameraToBounds = (box: THREE.Box3, topDown = false): void => {
  if (!camera || !controls || box.isEmpty()) return
  const size = box.getSize(new THREE.Vector3())
  const center = box.getCenter(new THREE.Vector3())
  const maxDim = Math.max(size.x, size.y, size.z, 1)

  camera.near = Math.max(0.05, maxDim / 2000)
  camera.far = maxDim * 120
  const fov = THREE.MathUtils.degToRad(camera.fov) / 2
  const lim = Math.min(fov, Math.atan(Math.tan(fov) * camera.aspect))
  const dist = (Math.max(0.5, size.length() / 2) / Math.sin(lim)) * (topDown ? 1.05 : 1.1)
  const dir = topDown
    ? new THREE.Vector3(0.01, 1.0, 0.08).normalize()
    : new THREE.Vector3(0.56, 0.78, 0.85).normalize()

  const prevDamp = controls.enableDamping
  controls.enableDamping = false
  camera.position.copy(center).addScaledVector(dir, dist)
  camera.updateProjectionMatrix()
  controls.target.copy(center)
  controls.minDistance = 0.6
  controls.maxDistance = Math.max(maxDim * 6, dist * 2)
  controls.maxPolarAngle = Math.PI / 2.02
  controls.update()
  controls.enableDamping = prevDamp
}

const resetView = (): void => {
  if (defaultCameraBounds) fitCameraToBounds(defaultCameraBounds, false)
}

const setTopView = (): void => {
  if (defaultCameraBounds) fitCameraToBounds(defaultCameraBounds, true)
}

const focusPoint3D = (wx: number, wy: number, wz: number): void => {
  if (!camera || !controls) return
  const target = new THREE.Vector3(wx - structureCenter.x, wy, wz - structureCenter.z)
  const dir = new THREE.Vector3(0.55, 0.72, 0.75).normalize()
  const prevDamp = controls.enableDamping
  controls.enableDamping = false
  controls.target.copy(target)
  camera.position.copy(target).addScaledVector(dir, 4.8)
  camera.updateProjectionMatrix()
  controls.update()
  controls.enableDamping = prevDamp
}

const focusFireOrigin = (): void => {
  if (!props.fireOrigin) return
  focusPoint3D(props.fireOrigin.x, 0.8, props.fireOrigin.z)
}

const matchPlanWindow = (semWin: SemanticWindow, index: number, planWins: PlanWindowElement[]): PlanWindowElement | undefined => {
  if (planWins[index]) {
    const pw = planWins[index]!
    if (Math.hypot(pw.x - semWin.position.x, pw.z - semWin.position.z) < 0.8) return pw
  }
  return planWins.find((pw) => Math.hypot(pw.x - semWin.position.x, pw.z - semWin.position.z) < 0.8)
}

const createDynamicLayer = (): void => {
  if (!scene) return
  if (simRoot) {
    scene.remove(simRoot)
    disposeObject(simRoot)
    simRoot = null
  }

  const root = new THREE.Group()
  root.position.set(-structureCenter.x, 0, -structureCenter.z)

  // 1. Fire Origin Beacon + Radial Heat Footprint + PointLight
  fireOriginGroup = new THREE.Group()
  fireOriginGroup.visible = false
  const ringMat = new THREE.MeshBasicMaterial({ color: 0xf97316, side: THREE.DoubleSide, transparent: true, opacity: 0.9 })
  fireOriginRing = new THREE.Mesh(new THREE.RingGeometry(0.24, 0.36, 32), ringMat)
  fireOriginRing.rotation.x = -Math.PI / 2
  fireOriginRing.position.y = 0.04
  fireOriginGroup.add(fireOriginRing)

  fireHeatRing = new THREE.Mesh(
    new THREE.RingGeometry(0.92, 1.0, 48),
    new THREE.MeshBasicMaterial({ color: 0xef4444, side: THREE.DoubleSide, transparent: true, opacity: 0.36 }),
  )
  fireHeatRing.rotation.x = -Math.PI / 2
  fireHeatRing.position.y = 0.032
  fireOriginGroup.add(fireHeatRing)

  const spireMat = new THREE.MeshBasicMaterial({ color: 0xfef08a, transparent: true, opacity: 0.92 })
  fireOriginSpire = new THREE.Mesh(new THREE.ConeGeometry(0.16, 0.72, 6), spireMat)
  fireOriginSpire.position.y = 0.38
  fireOriginGroup.add(fireOriginSpire)

  fireLight = new THREE.PointLight(0xff7828, 3.2, 16, 1.4)
  fireLight.position.set(0, 1.25, 0)
  fireOriginGroup.add(fireLight)
  root.add(fireOriginGroup)

  // 2. Hover floor target reticle
  reticleGroup = new THREE.Group()
  reticleGroup.visible = false
  reticleRing = new THREE.Mesh(
    new THREE.RingGeometry(0.20, 0.30, 28),
    new THREE.MeshBasicMaterial({ color: 0xef4444, side: THREE.DoubleSide, transparent: true, opacity: 0.92 }),
  )
  reticleRing.rotation.x = -Math.PI / 2
  reticleRing.position.y = 0.045
  reticleGroup.add(reticleRing)
  const crossPin = new THREE.Mesh(
    new THREE.CylinderGeometry(0.025, 0.025, 0.65, 8),
    new THREE.MeshBasicMaterial({ color: 0xfef08a, transparent: true, opacity: 0.8 }),
  )
  crossPin.position.y = 0.34
  reticleGroup.add(crossPin)
  root.add(reticleGroup)

  // 3. Fire cell InstancedMeshes (outer flames + glowing core)
  const flameConeGeom = new THREE.ConeGeometry(0.54, 1.0, 5)
  flameConeGeom.translate(0, 0.5, 0)
  const flameMat = new THREE.MeshBasicMaterial({
    color: 0xffffff,
    transparent: true,
    opacity: 0.82,
    depthWrite: false,
  })
  fireOuterInst = new THREE.InstancedMesh(flameConeGeom, flameMat, MAX_FIRE_CELLS)
  fireOuterInst.frustumCulled = false
  fireOuterInst.setColorAt(0, new THREE.Color(0xf97316))
  fireOuterInst.count = 0
  root.add(fireOuterInst)

  const coreGeom = new THREE.OctahedronGeometry(0.32, 0)
  coreGeom.translate(0, 0.38, 0)
  const coreMat = new THREE.MeshBasicMaterial({
    color: 0xffffff,
    transparent: true,
    opacity: 0.9,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  })
  fireCoreInst = new THREE.InstancedMesh(coreGeom, coreMat, MAX_FIRE_CELLS)
  fireCoreInst.frustumCulled = false
  fireCoreInst.setColorAt(0, new THREE.Color(0xfef08a))
  fireCoreInst.count = 0
  root.add(fireCoreInst)

  // 4. Smoke Layer InstancedMesh
  const smokeGeom = new THREE.DodecahedronGeometry(0.56, 0)
  const smokeMat = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    transparent: true,
    opacity: 0.38,
    roughness: 0.98,
    depthWrite: false,
  })
  smokeInst = new THREE.InstancedMesh(smokeGeom, smokeMat, MAX_SMOKE_CELLS)
  smokeInst.frustumCulled = false
  smokeInst.setColorAt(0, new THREE.Color(0x475569))
  smokeInst.count = 0
  root.add(smokeInst)

  // 5. Evacuee 3D Human Figures (Torso + Head + Floor Ring)
  const torsoGeom = new THREE.CylinderGeometry(0.11, 0.145, 0.90, 10)
  const torsoMat = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.42, metalness: 0.08 })
  agentTorsoInst = new THREE.InstancedMesh(torsoGeom, torsoMat, MAX_AGENTS)
  agentTorsoInst.frustumCulled = false
  agentTorsoInst.castShadow = true
  agentTorsoInst.setColorAt(0, new THREE.Color(0x2dd4bf))
  agentTorsoInst.count = 0
  agentTorsoInst.userData = { kind: 'agent-inst' }
  root.add(agentTorsoInst)

  const headGeom = new THREE.SphereGeometry(0.135, 10, 8)
  const headMat = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.38, metalness: 0.05 })
  agentHeadInst = new THREE.InstancedMesh(headGeom, headMat, MAX_AGENTS)
  agentHeadInst.frustumCulled = false
  agentHeadInst.castShadow = true
  agentHeadInst.setColorAt(0, new THREE.Color(0xe2e8f0))
  agentHeadInst.count = 0
  agentHeadInst.userData = { kind: 'agent-inst' }
  root.add(agentHeadInst)

  const aRingGeom = new THREE.RingGeometry(0.20, 0.27, 20)
  aRingGeom.rotateX(-Math.PI / 2)
  const aRingMat = new THREE.MeshBasicMaterial({ color: 0xffffff, side: THREE.DoubleSide, transparent: true, opacity: 0.85 })
  agentRingInst = new THREE.InstancedMesh(aRingGeom, aRingMat, MAX_AGENTS)
  agentRingInst.frustumCulled = false
  agentRingInst.setColorAt(0, new THREE.Color(0x2dd4bf))
  agentRingInst.count = 0
  root.add(agentRingInst)

  // 6. Flow directional chevrons
  const flowGeom = new THREE.ConeGeometry(0.11, 0.36, 4)
  flowGeom.rotateX(Math.PI / 2)
  const flowMat = new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.55 })
  flowInst = new THREE.InstancedMesh(flowGeom, flowMat, MAX_FLOW)
  flowInst.frustumCulled = false
  flowInst.count = 0
  root.add(flowInst)

  // 7. Selected agent 3D trail line
  const trailGeom = new THREE.BufferGeometry()
  const trailMat = new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.9 })
  agentTrailLine = new THREE.Line(trailGeom, trailMat)
  agentTrailLine.visible = false
  root.add(agentTrailLine)

  simRoot = root
  scene.add(root)
}

const rebuildStructureContent = (): void => {
  if (!scene) return
  interactiveMeshes.length = 0
  doorVisualMap.clear()
  windowVisualMap.clear()
  zoneMeshMap.clear()

  if (structureRoot) {
    scene.remove(structureRoot)
    disposeObject(structureRoot)
    structureRoot = null
    floorHitPlane = null
  }

  const sem = semantic.value
  if (!sem) return

  const plan = sem.plan
  const bounds = sem.bounds
  const centerX = (bounds.minX + bounds.maxX) / 2
  const centerZ = (bounds.minZ + bounds.maxZ) / 2
  const prevCenter = structureCenter.clone()
  structureCenter = new THREE.Vector3(centerX, 0, centerZ)

  if (!simRoot || prevCenter.distanceTo(structureCenter) > 0.01) {
    createDynamicLayer()
  }

  const root = new THREE.Group()
  root.position.set(-centerX, 0, -centerZ)

  const wallTransparent = props.wallOpacity < 0.99
  const outerWallMat = new THREE.MeshStandardMaterial({
    color: 0x6b9ac4,
    roughness: 0.7,
    metalness: 0.06,
    transparent: wallTransparent,
    opacity: props.wallOpacity,
  })
  const innerWallMat = new THREE.MeshStandardMaterial({
    color: 0x4b7496,
    roughness: 0.78,
    metalness: 0.04,
    transparent: wallTransparent,
    opacity: props.wallOpacity,
  })
  const wallEdgeMat = new THREE.LineBasicMaterial({ color: 0xaee0f5, transparent: true, opacity: Math.min(0.45, props.wallOpacity * 0.45) })

  // 1. Walls
  const maxWallTop = props.cutawayWalls ? 1.45 : Number.POSITIVE_INFINITY
  const outerBoxes: SemanticBox[] = []
  const innerBoxes: SemanticBox[] = []
  sem.walls.forEach((box) => {
    if (box.disabled) return
    const bottom = box.position.y - box.dimensions.height / 2
    const top = box.position.y + box.dimensions.height / 2
    if (bottom >= maxWallTop - 0.02) return
    const clippedTop = Math.min(top, maxWallTop)
    const clippedH = Math.max(0.05, clippedTop - bottom)
    const clippedBox: SemanticBox = {
      ...box,
      position: { ...box.position, y: bottom + clippedH / 2 },
      dimensions: { ...box.dimensions, height: clippedH },
    }
    ;(isOuterWall(clippedBox, bounds) ? outerBoxes : innerBoxes).push(clippedBox)
  })
  const outerMesh = mergeBoxes(outerBoxes, outerWallMat, !wallTransparent)
  if (outerMesh) {
    root.add(outerMesh)
    root.add(new THREE.LineSegments(new THREE.EdgesGeometry(outerMesh.geometry, 24), wallEdgeMat))
  }
  const innerMesh = mergeBoxes(innerBoxes, innerWallMat, !wallTransparent)
  if (innerMesh) {
    root.add(innerMesh)
    root.add(new THREE.LineSegments(new THREE.EdgesGeometry(innerMesh.geometry, 24), wallEdgeMat))
  }

  // 2. Floor slabs + invisible click-hit plane for 3D fire/person placement
  const floorMat = new THREE.MeshStandardMaterial({ color: 0x0f2538, roughness: 0.92, metalness: 0.06 })
  const spanW = Math.max(2, bounds.maxX - bounds.minX)
  const spanD = Math.max(2, bounds.maxZ - bounds.minZ)
  const floorList = sem.floors.length
    ? sem.floors
    : [{ type: 'floor' as const, position: { x: centerX, y: 0, z: centerZ }, dimensions: { width: spanW, depth: spanD } }]
  floorList.forEach((fl) => {
    const geom = new THREE.PlaneGeometry(Math.max(0.2, fl.dimensions.width), Math.max(0.2, fl.dimensions.depth))
    const mesh = new THREE.Mesh(geom, floorMat)
    mesh.rotation.x = -Math.PI / 2
    mesh.position.set(fl.position.x, 0.01, fl.position.z)
    mesh.receiveShadow = true
    root.add(mesh)
  })

  const hitPlane = new THREE.Mesh(
    new THREE.PlaneGeometry(spanW + 4, spanD + 4),
    new THREE.MeshBasicMaterial({ visible: false, side: THREE.DoubleSide }),
  )
  hitPlane.rotation.x = -Math.PI / 2
  hitPlane.position.set(centerX, 0.02, centerZ)
  hitPlane.userData = { kind: 'floor-hit' }
  floorHitPlane = hitPlane
  root.add(hitPlane)

  // 3. Doors (hinge-pivoted dynamic swing + burn progress bar above each door)
  // Render from the same edited door IDs and coordinates sent to the simulator.
  const planDoors = plan?.doors ?? sem.doors.map((item, i) => ({
    id: 'D' + (i + 1), x: item.position.x, z: item.position.z,
    width: item.dimensions.width, height: item.dimensions.height, rotationY: item.rotationY,
    isExit: Boolean(item.isExit), doorRole: item.doorRole, doorMotion: item.doorMotion,
    disabled: Boolean(item.disabled), status: 'auto',
  }))
  planDoors.forEach((pDoor) => {
    const role = pDoor.doorRole ?? (pDoor.isExit ? 'building_exit' : 'room_door')
    const isExit = pDoor.isExit
    const isElevator = role === 'elevator_door'
    const doorW = Math.max(0.4, pDoor.width)
    const doorH = props.cutawayWalls ? Math.min(pDoor.height, 1.45) : pDoor.height
    const doorD = 0.08

    // Hinge pivot at left jamb edge so door swings cleanly without clipping walls
    const ux = Math.cos(pDoor.rotationY)
    const uz = -Math.sin(pDoor.rotationY)
    const hx = pDoor.x - ux * (doorW / 2)
    const hz = pDoor.z - uz * (doorW / 2)
    const pivot = new THREE.Group()
    pivot.position.set(hx, 0, hz)
    pivot.rotation.y = pDoor.rotationY

    const leafMat = new THREE.MeshStandardMaterial({ color: 0xb07d52, roughness: 0.55 })
    const leafGeom = new THREE.BoxGeometry(doorW, doorH, doorD)
    const leafMesh = new THREE.Mesh(leafGeom, leafMat)
    leafMesh.position.set(doorW / 2, doorH / 2, 0)
    leafMesh.castShadow = true
    leafMesh.userData = { kind: 'door', id: pDoor.id }
    interactiveMeshes.push(leafMesh)
    pivot.add(leafMesh)
    root.add(pivot)

    // Horizontal progress bar above door lintel (fixed orientation, left-anchored fill)
    const barW = Math.max(0.45, doorW * 0.86)
    const barHolder = new THREE.Group()
    barHolder.position.set(pDoor.x, doorH + 0.09, pDoor.z)
    barHolder.rotation.y = pDoor.rotationY

    const burnBarBg = new THREE.Mesh(
      new THREE.BoxGeometry(barW, 0.075, 0.12),
      new THREE.MeshBasicMaterial({ color: 0x0f172a, transparent: true, opacity: 0.85 }),
    )
    burnBarBg.visible = false
    barHolder.add(burnBarBg)

    const fillGeom = new THREE.BoxGeometry(barW, 0.085, 0.135)
    fillGeom.translate(barW / 2, 0, 0)
    const burnMat = new THREE.MeshBasicMaterial({ color: 0xf97316, transparent: true, opacity: 0.96 })
    const burnBar = new THREE.Mesh(fillGeom, burnMat)
    burnBar.position.set(-barW / 2, 0, 0)
    burnBar.visible = false
    barHolder.add(burnBar)
    root.add(barHolder)

    doorVisualMap.set(pDoor.id, {
      pivot,
      mesh: leafMesh,
      mat: leafMat,
      burnBarBg,
      burnBar,
      burnMat,
      isExit,
      isElevator,
      disabled: Boolean(pDoor.disabled || pDoor.status === 'disabled'),
      sliding: pDoor.doorMotion === 'sliding',
      x: pDoor.x,
      z: pDoor.z,
      baseYaw: pDoor.rotationY,
      currentSwing: 0,
      targetSwing: 0,
      baseHeight: doorH,
    })
  })

  // 4. Windows (frames + glass + breakable escape beacon)
  const planWindows = plan?.windows ?? []
  const floorLv = plan?.floorLevel ?? 1
  const winLimitY = props.cutawayWalls ? 1.85 : Number.POSITIVE_INFINITY

  ;(sem.windows as SemanticWindow[]).forEach((win, idx) => {
    const pWin = matchPlanWindow(win, idx, planWindows)
    const elig = pWin && plan ? evaluateWindowEscape(pWin, plan, floorLv) : { eligible: false, reason: '未关联平面图' }

    const sillY = win.position.y - win.dimensions.height / 2
    const topY = Math.min(win.position.y + win.dimensions.height / 2, winLimitY)
    const h = Math.max(0.28, topY - sillY)
    const cy = sillY + h / 2
    const depth = Math.max(0.08, win.dimensions.depth + 0.04)

    const glassMat = new THREE.MeshPhysicalMaterial({
      color: 0x38bdf8,
      transparent: true,
      opacity: 0.65,
      roughness: 0.15,
      metalness: 0.05,
    })
    const glassMesh = new THREE.Mesh(
      boxGeometry({
        position: { x: win.position.x, y: cy, z: win.position.z },
        dimensions: { width: Math.max(0.1, win.dimensions.width - 0.08), height: Math.max(0.1, h - 0.06), depth: 0.035 },
        rotationY: win.rotationY,
      }),
      glassMat,
    )
    if (pWin) glassMesh.userData = { kind: 'window', id: pWin.id }
    interactiveMeshes.push(glassMesh)
    root.add(glassMesh)

    const ft = 0.045
    const ux = Math.cos(win.rotationY)
    const uz = -Math.sin(win.rotationY)
    const hw = Math.max(0.06, win.dimensions.width / 2 - ft / 2)
    const hh = Math.max(0.06, h / 2 - ft / 2)
    const fBoxes: BoxLike[] = [
      { position: { x: win.position.x - ux * hw, y: cy, z: win.position.z - uz * hw }, dimensions: { width: ft, height: h, depth }, rotationY: win.rotationY },
      { position: { x: win.position.x + ux * hw, y: cy, z: win.position.z + uz * hw }, dimensions: { width: ft, height: h, depth }, rotationY: win.rotationY },
      { position: { x: win.position.x, y: cy + hh, z: win.position.z }, dimensions: { width: win.dimensions.width, height: ft, depth }, rotationY: win.rotationY },
      { position: { x: win.position.x, y: cy - hh, z: win.position.z }, dimensions: { width: win.dimensions.width, height: ft, depth: depth + 0.04 }, rotationY: win.rotationY },
    ]
    if (win.dimensions.width >= 1.2) {
      fBoxes.push({ position: { x: win.position.x, y: cy, z: win.position.z }, dimensions: { width: ft * 0.85, height: h, depth: depth * 0.9 }, rotationY: win.rotationY })
    }
    const frameMat = new THREE.MeshStandardMaterial({ color: 0x0284c7, roughness: 0.4, metalness: 0.35 })
    const frameMesh = mergeBoxes(fBoxes, frameMat, false)
    if (frameMesh) {
      if (pWin) frameMesh.userData = { kind: 'window', id: pWin.id }
      interactiveMeshes.push(frameMesh)
      root.add(frameMesh)
    }

    const beacon = new THREE.Mesh(
      boxGeometry({ position: { x: win.position.x, y: cy + hh + 0.07, z: win.position.z }, dimensions: { width: Math.min(win.dimensions.width * 0.68, 0.95), height: 0.06, depth: 0.09 }, rotationY: win.rotationY }),
      new THREE.MeshBasicMaterial({ color: 0xfb923c }),
    )
    beacon.visible = false
    root.add(beacon)

    if (pWin) {
      windowVisualMap.set(pWin.id, {
        glassMesh,
        glassMat,
        frameMesh,
        frameMat,
        beaconMesh: beacon,
        eligible: elig.eligible,
        baseEscapable: Boolean(pWin.usableForEscape && elig.eligible),
        x: win.position.x,
        z: win.position.z,
      })
    }
  })

  // 5. Stairs & Elevators
  const stairBoxes: BoxLike[] = []
  ;(sem.stairs ?? []).forEach((st) => {
    const w = Math.max(0.8, st.dimensions.width)
    const d = Math.max(1.2, st.dimensions.depth)
    const h = props.cutawayWalls ? Math.min(st.dimensions.height, 1.55) : Math.max(2.0, st.dimensions.height)
    const flights = Math.max(1, Math.min(2, st.flights || 2))
    const landing = Math.min(Math.max(0.6, st.landingDepth || 1.2), d * 0.55)
    const well = flights >= 2 ? Math.max(0.05, st.wellGap ?? 0.06) : 0
    const flightW = flights >= 2 ? Math.max(0.4, (w - well) / 2) : w
    const runDepth = Math.max(0.8, d - landing)
    const midY = flights >= 2 ? Math.min(1.5, st.dimensions.height / 2) : h
    const steps1 = Math.max(2, (st.stepsFirst || 9) - 1)
    const tread1 = runDepth / steps1
    const rise1 = (st.dimensions.height / 2) / steps1
    const leftX = flights >= 2 ? -w / 2 + flightW / 2 : 0
    const cos = Math.cos(st.rotationY)
    const sin = Math.sin(st.rotationY)
    const toW = (lx: number, ly: number, lz: number, bw: number, bh: number, bd: number): BoxLike => ({
      position: { x: st.position.x + lx * cos + lz * sin, y: ly, z: st.position.z - lx * sin + lz * cos },
      dimensions: { width: bw, height: bh, depth: bd },
      rotationY: st.rotationY,
    })
    for (let i = 0; i < steps1; i++) {
      const topY = (i + 1) * rise1
      if (topY > midY + 0.2 && props.cutawayWalls) continue
      const stepH = Math.min(topY, Math.max(rise1 * 1.45, 0.22))
      stairBoxes.push(toW(leftX, topY - stepH / 2, d / 2 - (i + 0.5) * tread1, flightW, stepH, tread1 * 1.02))
    }
    stairBoxes.push(toW(0, midY - 0.07, -d / 2 + landing / 2, w, 0.14, landing))
  })
  const stairMesh = mergeBoxes(stairBoxes, new THREE.MeshStandardMaterial({ color: 0x34d399, roughness: 0.6 }))
  if (stairMesh) root.add(stairMesh)

  const elevBoxes: BoxLike[] = []
  ;(sem.elevators ?? []).forEach((el) => {
    const h = props.cutawayWalls ? 1.45 : Math.max(2.0, el.dimensions.height)
    elevBoxes.push({
      position: { x: el.position.x, y: h / 2, z: el.position.z },
      dimensions: { width: Math.max(0.7, el.dimensions.width - 0.16), height: h * 0.88, depth: Math.max(0.7, el.dimensions.depth - 0.16) },
      rotationY: el.rotationY,
    })
  })
  const elevMesh = mergeBoxes(elevBoxes, new THREE.MeshStandardMaterial({ color: 0xef4444, transparent: true, opacity: 0.32, roughness: 0.45 }), false)
  if (elevMesh) {
    root.add(elevMesh)
    root.add(new THREE.LineSegments(new THREE.EdgesGeometry(elevMesh.geometry, 24), new THREE.LineBasicMaterial({ color: 0xf87171 })))
  }

  const structBounds = new THREE.Box3().setFromObject(root)

  // 6. Furniture / Combustibles
  const rawFurniture = sem.furniture ?? []
  const clusters = clusteredFurniture.value
  const combustibles = plan?.combustibles ?? []
  emit('stats-update', {
    clusteredCount: clusters.length,
    rawCount: rawFurniture.length,
    combustibleCount: combustibles.length,
  })

  if (props.furnitureMode === 'combustibles' && combustibles.length) {
    combustibles.forEach((zone: PlanCombustibleZone) => {
      const parts = buildCombustible3DParts(zone)
      const list: THREE.Mesh[] = []
      parts.forEach((part) => {
        const mat = new THREE.MeshStandardMaterial({ color: part.color, roughness: 0.65 })
        const mesh = new THREE.Mesh(
          boxGeometry({
            position: { x: part.x, y: part.y, z: part.z },
            dimensions: { width: part.width, height: part.height, depth: part.depth },
            rotationY: 0,
          }),
          mat,
        )
        mesh.castShadow = true
        mesh.receiveShadow = true
        mesh.userData = { kind: 'zone', id: zone.id, baseColor: part.color }
        interactiveMeshes.push(mesh)
        list.push(mesh)
        root.add(mesh)
      })
      zoneMeshMap.set(zone.id, list)
    })
  } else if (props.furnitureMode === 'clustered' && clusters.length) {
    const clusterMat = new THREE.MeshStandardMaterial({ color: 0xca8a04, roughness: 0.72, metalness: 0.05 })
    const cBoxes: BoxLike[] = clusters.map((c) => ({
      position: { x: c.x, y: c.height / 2, z: c.z },
      dimensions: { width: c.width, height: c.height, depth: c.depth },
      rotationY: 0,
    }))
    const merged = mergeBoxes(cBoxes, clusterMat, true)
    if (merged) {
      root.add(merged)
      root.add(new THREE.LineSegments(new THREE.EdgesGeometry(merged.geometry, 24), new THREE.LineBasicMaterial({ color: 0xfde68a, transparent: true, opacity: 0.45 })))
    }
  } else if (props.furnitureMode === 'raw' && rawFurniture.length) {
    const rawMat = new THREE.MeshStandardMaterial({ color: 0x6b8298, roughness: 0.85 })
    const inst = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), rawMat, rawFurniture.length)
    const dummy = new THREE.Object3D()
    rawFurniture.forEach((box, idx) => {
      dummy.position.set(box.position.x, box.position.y, box.position.z)
      dummy.rotation.set(0, box.rotationY, 0)
      dummy.scale.set(Math.max(0.02, box.dimensions.width), Math.max(0.02, box.dimensions.height), Math.max(0.02, box.dimensions.depth))
      dummy.updateMatrix()
      inst.setMatrixAt(idx, dummy.matrix)
    })
    inst.instanceMatrix.needsUpdate = true
    root.add(inst)
  }

  structureRoot = root
  scene.add(root)

  const wasEmpty = !defaultCameraBounds
  defaultCameraBounds = structBounds.isEmpty() ? new THREE.Box3().setFromObject(root) : structBounds
  if (wasEmpty) {
    fitCameraToBounds(defaultCameraBounds, false)
  }

  syncElementHighlights()
  syncSimulationVisuals()
}

// Fast in-place updates for doors, windows, combustible highlights without rebuilding walls
const syncElementHighlights = (): void => {
  const frame = props.currentFrame
  const blockedSet = new Set([...props.blockedDoorIds, ...(frame?.blockedDoors ?? [])])
  const burningMap = new Map((frame?.burningDoors ?? []).map((b) => [b.id, b]))
  const escapableSet = new Set(props.escapableWindowIds)
  const ignitedSet = new Set(frame?.ignitedZones ?? [])

  const activeAgents = frame?.agents.filter(([, , , st]) => st !== 3 && st !== 4) ?? []

  doorVisualMap.forEach((entry, id) => {
    const isSelected = id === props.selectedDoorId
    const burnInfo = burningMap.get(id)
    const isBlocked = blockedSet.has(id) || entry.isElevator || entry.disabled
    let color = 0xb07d52
    let emissive = 0x000000
    let targetSwing = 0

    if (burnInfo?.burnedThrough) {
      color = 0x450a0a
      emissive = 0x991b1b
      targetSwing = 0
    } else if (burnInfo) {
      color = 0xf97316
      emissive = 0x9a3412
      targetSwing = 0
    } else if (isBlocked) {
      color = 0xdc2626
      emissive = 0x7f1d1d
      targetSwing = 0
    } else {
      if (entry.isExit) {
        color = 0x10b981
        emissive = 0x064e3b
      } else if (entry.isElevator) {
        color = 0xd97706
      }
      if (props.workbenchMode === 'drill' && frame) {
        const someoneNear = activeAgents.some(([, ax, az]) => Math.hypot(ax - entry.x, az - entry.z) <= 1.75)
        if (someoneNear) targetSwing = Math.PI / 2
        else if (entry.isExit) targetSwing = 0.52
      }
    }

    if (isSelected) {
      color = 0xfacc15
      emissive = 0x713f12
    }

    entry.targetSwing = targetSwing
    // Seeking or high playback speeds can place a person in a doorway immediately.
    if (isBlocked || targetSwing === Math.PI / 2) entry.currentSwing = targetSwing
    entry.mat.color.setHex(color)
    entry.mat.emissive.setHex(emissive)

    if (burnInfo) {
      entry.burnBarBg.visible = true
      entry.burnBar.visible = true
      entry.burnBar.scale.x = Math.max(0.08, Math.min(1, burnInfo.progress))
      entry.burnMat.color.setHex(burnInfo.burnedThrough ? 0xef4444 : burnInfo.progress >= 0.6 ? 0xf97316 : 0xfde047)
    } else if (blockedSet.has(id) && !entry.isElevator) {
      entry.burnBarBg.visible = true
      entry.burnBar.visible = true
      entry.burnBar.scale.x = 1
      entry.burnMat.color.setHex(0xdc2626)
    } else {
      entry.burnBarBg.visible = false
      entry.burnBar.visible = false
    }
  })

  const breakingAgents = frame?.agents.filter(([, , , st]) => st === 5) ?? []

  windowVisualMap.forEach((entry, id) => {
    const isSelected = id === props.selectedWindowId
    const escapable = props.workbenchMode === 'drill'
      ? (escapableSet.has(id) && entry.eligible)
      : entry.baseEscapable
    const isBreaking = Boolean(
      props.workbenchMode === 'drill'
      && escapable
      && breakingAgents.some(([, ax, az]) => Math.hypot(ax - entry.x, az - entry.z) <= 1.45),
    )

    let glassColor = 0x9fd8f2
    let frameColor = 0x3b5972
    let emissive = 0x000000
    let opacity = 0.5

    if (isBreaking) {
      glassColor = 0xfef08a
      frameColor = 0xf97316
      emissive = 0xc2410c
      opacity = 0.24
    } else if (props.highlightWindows) {
      if (escapable) {
        glassColor = 0xfb923c
        frameColor = 0xea580c
        emissive = 0x7c2d12
        opacity = 0.8
      } else if (entry.eligible) {
        glassColor = 0x38bdf8
        frameColor = 0x0284c7
        emissive = 0x0c4a6e
        opacity = 0.65
      } else {
        glassColor = 0x94a3b8
        frameColor = 0x475569
        opacity = 0.45
      }
    }
    if (isSelected) {
      frameColor = 0xfacc15
      emissive = 0x854d0e
      opacity = 0.92
    }

    entry.glassMat.color.setHex(glassColor)
    entry.glassMat.emissive.setHex(emissive)
    entry.glassMat.opacity = opacity
    entry.frameMat.color.setHex(frameColor)
    entry.frameMat.emissive.setHex(isSelected ? 0x713f12 : isBreaking ? 0x9a3412 : 0x000000)
    if (entry.beaconMesh) {
      entry.beaconMesh.visible = escapable
      entry.beaconMesh.scale.setScalar(isBreaking ? 1.28 : 1.0)
    }
  })

  zoneMeshMap.forEach((meshes, id) => {
    const isSelected = id === props.selectedZoneId
    const isIgnited = ignitedSet.has(id)
    meshes.forEach((m) => {
      const mat = m.material as THREE.MeshStandardMaterial
      const baseColor = (m.userData.baseColor as number) ?? 0xd97706
      if (isIgnited) {
        mat.color.setHex(0xf97316)
        mat.emissive.setHex(0x9a3412)
      } else if (isSelected) {
        mat.color.setHex(0xfacc15)
        mat.emissive.setHex(0x713f12)
      } else {
        mat.color.setHex(baseColor)
        mat.emissive.setHex(0x000000)
      }
    })
  })
}

const syncSimulationVisuals = (): void => {
  const sem = semantic.value
  const cellSize = sem?.plan ? Math.max(0.24, Math.min(0.45, 0.34)) : 0.34
  const frame = props.currentFrame
  const isDrill = props.workbenchMode === 'drill'

  // 1. Fire Origin Beacon + Radial Heat Ring
  if (fireOriginGroup && fireLight) {
    if (isDrill && props.fireOrigin) {
      fireOriginGroup.visible = true
      fireOriginGroup.position.set(props.fireOrigin.x, 0, props.fireOrigin.z)
      const hrrBoost = frame ? Math.min(7.5, 2.5 + frame.hrrKw / 650) : 3.0
      fireLight.intensity = hrrBoost
      if (fireHeatRing) {
        const rad = frame ? Math.max(0.55, frame.fireRadiusM) : 0.65
        fireHeatRing.scale.set(rad, rad, 1)
        fireHeatRing.visible = Boolean(frame)
      }
    } else {
      fireOriginGroup.visible = false
      fireLight.intensity = 0
    }
  }

  // 2. Fire Cells InstancedMesh (cache base coordinates for 60fps animate flicker)
  cachedCellSize = cellSize
  if (fireOuterInst && fireCoreInst) {
    if (!isDrill || !frame?.fireCells.length) {
      cachedFireCells = []
      fireOuterInst.count = 0
      fireCoreInst.count = 0
    } else {
      const cells = frame.fireCells
      const n = Math.min(cells.length, MAX_FIRE_CELLS)
      cachedFireCells = cells.slice(0, n)
      fireOuterInst.count = n
      fireCoreInst.count = n
      for (let i = 0; i < n; i++) {
        const [fx, fz, inten] = cells[i]!
        const s = Math.max(0.28, inten)
        const flameH = 0.42 + s * 1.38
        const flameW = cellSize * (0.85 + s * 0.65)
        tmpDummy.position.set(fx, 0.03, fz)
        tmpDummy.rotation.set(0, (i * 1.17) % (Math.PI * 2), 0)
        tmpDummy.scale.set(flameW, flameH, flameW)
        tmpDummy.updateMatrix()
        fireOuterInst.setMatrixAt(i, tmpDummy.matrix)
        tmpColor.setRGB(1.0, Math.max(0.18, 0.56 - s * 0.34), 0.06)
        fireOuterInst.setColorAt(i, tmpColor)

        tmpDummy.scale.set(flameW * 0.72, flameH * 0.85, flameW * 0.72)
        tmpDummy.updateMatrix()
        fireCoreInst.setMatrixAt(i, tmpDummy.matrix)
        tmpColor.setRGB(1.0, 0.94, Math.max(0.35, 0.72 - s * 0.25))
        fireCoreInst.setColorAt(i, tmpColor)
      }
      fireOuterInst.instanceMatrix.needsUpdate = true
      if (fireOuterInst.instanceColor) fireOuterInst.instanceColor.needsUpdate = true
      fireCoreInst.instanceMatrix.needsUpdate = true
      if (fireCoreInst.instanceColor) fireCoreInst.instanceColor.needsUpdate = true
    }
  }

  // 3. Smoke Layer InstancedMesh (cache for gentle ceiling billow)
  cachedSmokeAltitude = props.cutawayWalls ? 1.24 : 2.15
  if (smokeInst) {
    if (!isDrill || !props.showSmoke || !frame?.smokeCells.length) {
      cachedSmokeCells = []
      smokeInst.count = 0
    } else {
      const cells = frame.smokeCells
      const n = Math.min(cells.length, MAX_SMOKE_CELLS)
      cachedSmokeCells = cells.slice(0, n)
      smokeInst.count = n
      for (let i = 0; i < n; i++) {
        const [sx, sz, dens] = cells[i]!
        const sc = cellSize * (1.25 + dens * 1.15)
        const thick = 0.24 + dens * 0.46
        tmpDummy.position.set(sx, cachedSmokeAltitude + dens * 0.14, sz)
        tmpDummy.rotation.set(0, (i * 0.73) % (Math.PI * 2), 0)
        tmpDummy.scale.set(sc, thick, sc)
        tmpDummy.updateMatrix()
        smokeInst.setMatrixAt(i, tmpDummy.matrix)
        const shade = Math.max(0.12, 0.46 - dens * 0.28)
        tmpColor.setRGB(shade, shade * 1.04, shade * 1.15)
        smokeInst.setColorAt(i, tmpColor)
      }
      smokeInst.instanceMatrix.needsUpdate = true
      if (smokeInst.instanceColor) smokeInst.instanceColor.needsUpdate = true
    }
  }

  // 4. 3D Evacuee Figures (interpolated playback OR initial setup positions)
  renderedAgentIds = []
  activeAgentFollowPos = null
  if (agentTorsoInst && agentHeadInst && agentRingInst) {
    if (!isDrill) {
      agentTorsoInst.count = 0
      agentHeadInst.count = 0
      agentRingInst.count = 0
    } else if (frame) {
      const nextMap = new Map((props.nextFrame?.agents ?? []).map((a) => [a[0], a]))
      const alpha = Math.max(0, Math.min(1, props.interpAlpha))
      let count = 0

      for (const [aid, wx, wz, state, fedPct = 0] of frame.agents) {
        if (state === 3 || count >= MAX_AGENTS) continue
        const { x: ax, z: az, dx, dz } = agentPose(wx, wz, nextMap.get(aid), alpha)
        const yaw = Math.hypot(dx, dz) > 0.02 ? Math.atan2(dx, dz) : 0

        const isSelected = aid === props.selectedAgentId
        if (isSelected) {
          activeAgentFollowPos = { x: ax, z: az }
        }

        let bodyHex = 0x38bdf8 // waiting
        if (state === 1) bodyHex = 0x2dd4bf
        else if (state === 2) bodyHex = 0xfbbf24
        else if (state === 5) bodyHex = 0xfb923c
        else if (state === 4) bodyHex = 0xef4444

        const isFallen = state === 4
        // Torso
        if (isFallen) {
          tmpDummy.position.set(ax, 0.14, az)
          tmpDummy.rotation.set(Math.PI / 2, yaw, 0)
          tmpDummy.scale.set(1, 0.85, 1)
        } else {
          tmpDummy.position.set(ax, 0.62, az)
          tmpDummy.rotation.set(0, yaw, 0)
          tmpDummy.scale.set(1, 1, 1)
        }
        tmpDummy.updateMatrix()
        agentTorsoInst.setMatrixAt(count, tmpDummy.matrix)
        tmpColor.setHex(bodyHex)
        agentTorsoInst.setColorAt(count, tmpColor)

        // Head
        if (isFallen) {
          tmpDummy.position.set(ax + Math.sin(yaw) * 0.48, 0.16, az + Math.cos(yaw) * 0.48)
        } else {
          tmpDummy.position.set(ax, 1.24, az)
        }
        tmpDummy.rotation.set(0, 0, 0)
        tmpDummy.scale.set(1, 1, 1)
        tmpDummy.updateMatrix()
        agentHeadInst.setMatrixAt(count, tmpDummy.matrix)
        tmpColor.setHex(isSelected ? 0xfef08a : fedPct >= 45 ? 0xfca5a5 : 0xf1f5f9)
        agentHeadInst.setColorAt(count, tmpColor)

        // Floor Halo Ring
        const ringScale = isSelected ? 1.75 : state === 5 ? 1.45 : 1.0
        tmpDummy.position.set(ax, 0.035, az)
        tmpDummy.rotation.set(0, 0, 0)
        tmpDummy.scale.set(ringScale, 1, ringScale)
        tmpDummy.updateMatrix()
        agentRingInst.setMatrixAt(count, tmpDummy.matrix)
        tmpColor.setHex(isSelected ? 0xfacc15 : bodyHex)
        agentRingInst.setColorAt(count, tmpColor)

        renderedAgentIds.push(aid)
        count++
      }

      agentTorsoInst.count = count
      agentHeadInst.count = count
      agentRingInst.count = count
      agentTorsoInst.instanceMatrix.needsUpdate = true
      if (agentTorsoInst.instanceColor) agentTorsoInst.instanceColor.needsUpdate = true
      agentHeadInst.instanceMatrix.needsUpdate = true
      if (agentHeadInst.instanceColor) agentHeadInst.instanceColor.needsUpdate = true
      agentRingInst.instanceMatrix.needsUpdate = true
      if (agentRingInst.instanceColor) agentRingInst.instanceColor.needsUpdate = true
    } else {
      // Pre-run occupant setup
      const list = props.occupants
      const count = Math.min(list.length, MAX_AGENTS)
      for (let i = 0; i < count; i++) {
        const occ = list[i]!
        const isSelected = occ.id === props.selectedAgentId
        const hex = occ.source === 'manual' ? 0xc084fc : occ.profile === 'slow' ? 0xfbbf24 : 0x38bdf8

        tmpDummy.position.set(occ.x, 0.62, occ.z)
        tmpDummy.rotation.set(0, 0, 0)
        tmpDummy.scale.set(1, 1, 1)
        tmpDummy.updateMatrix()
        agentTorsoInst.setMatrixAt(i, tmpDummy.matrix)
        tmpColor.setHex(hex)
        agentTorsoInst.setColorAt(i, tmpColor)

        tmpDummy.position.set(occ.x, 1.24, occ.z)
        tmpDummy.updateMatrix()
        agentHeadInst.setMatrixAt(i, tmpDummy.matrix)
        tmpColor.setHex(isSelected ? 0xfef08a : 0xf1f5f9)
        agentHeadInst.setColorAt(i, tmpColor)

        tmpDummy.position.set(occ.x, 0.035, occ.z)
        tmpDummy.scale.set(isSelected ? 1.75 : 1.0, 1, isSelected ? 1.75 : 1.0)
        tmpDummy.updateMatrix()
        agentRingInst.setMatrixAt(i, tmpDummy.matrix)
        tmpColor.setHex(isSelected ? 0xfacc15 : hex)
        agentRingInst.setColorAt(i, tmpColor)

        renderedAgentIds.push(occ.id)
      }
      agentTorsoInst.count = count
      agentHeadInst.count = count
      agentRingInst.count = count
      agentTorsoInst.instanceMatrix.needsUpdate = true
      if (agentTorsoInst.instanceColor) agentTorsoInst.instanceColor.needsUpdate = true
      agentHeadInst.instanceMatrix.needsUpdate = true
      if (agentHeadInst.instanceColor) agentHeadInst.instanceColor.needsUpdate = true
      agentRingInst.instanceMatrix.needsUpdate = true
      if (agentRingInst.instanceColor) agentRingInst.instanceColor.needsUpdate = true
    }
  }

  // 5. Flow guide arrows
  if (flowInst) {
    const vecs = props.currentFrame?.flowVectors ?? props.flowVectors
    if (!isDrill || !props.showFlow || !vecs.length) {
      flowInst.count = 0
    } else {
      const n = Math.min(vecs.length, MAX_FLOW)
      flowInst.count = n
      for (let i = 0; i < n; i++) {
        const [fx, fz, dx, dz] = vecs[i]!
        tmpDummy.position.set(fx, 0.06, fz)
        tmpDummy.rotation.set(0, Math.atan2(dx, dz), 0)
        tmpDummy.scale.set(1, 1, 1)
        tmpDummy.updateMatrix()
        flowInst.setMatrixAt(i, tmpDummy.matrix)
      }
      flowInst.instanceMatrix.needsUpdate = true
    }
  }

  // 6. Selected Agent 3D Breadcrumb Trail
  if (agentTrailLine) {
    if (isDrill && props.selectedAgentId && props.frames.length) {
      const endIdx = Math.min(props.frames.length - 1, Math.max(0, props.currentFrameIndex))
      const pts: THREE.Vector3[] = []
      for (let i = 0; i <= endIdx; i++) {
        const found = props.frames[i]?.agents.find(([aid]) => aid === props.selectedAgentId)
        if (found) pts.push(new THREE.Vector3(found[1], 0.09, found[2]))
      }
      if (pts.length >= 2) {
        agentTrailLine.geometry.dispose()
        agentTrailLine.geometry = new THREE.BufferGeometry().setFromPoints(pts)
        agentTrailLine.visible = true
      } else {
        agentTrailLine.visible = false
      }
    } else {
      agentTrailLine.visible = false
    }
  }
}

const initScene = (): void => {
  const container = host.value
  if (!container) return

  scene = new THREE.Scene()
  scene.background = new THREE.Color(SCENE_BG)

  const width = Math.max(container.clientWidth, 320)
  const height = Math.max(container.clientHeight, 320)
  camera = new THREE.PerspectiveCamera(42, width / height, 0.1, 400)

  renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' })
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
  renderer.setSize(width, height)
  renderer.shadowMap.enabled = true
  container.appendChild(renderer.domElement)

  controls = new OrbitControls(camera, renderer.domElement)
  controls.enableDamping = true
  controls.dampingFactor = 0.08

  scene.add(new THREE.HemisphereLight(0xe0f2fe, 0x0f172a, 1.1))
  const sun = new THREE.DirectionalLight(0xfffbeb, 1.05)
  sun.position.set(14, 24, 16)
  sun.castShadow = true
  scene.add(sun)

  gridHelper = new THREE.GridHelper(60, 60, 0x1b9cc4, 0x0f2b44)
  gridHelper.position.y = -0.02
  gridHelper.visible = props.showGrid
  scene.add(gridHelper)

  createDynamicLayer()

  const clock = new THREE.Clock()
  const animate = (): void => {
    animFrame = window.requestAnimationFrame(animate)
    const t = clock.getElapsedTime()

    // Subtle animated fire pulse & dynamic light flicker
    if (fireOriginGroup?.visible) {
      const pulse = 1 + Math.sin(t * 7.5) * 0.14
      if (fireOriginRing) fireOriginRing.scale.set(pulse, pulse, 1)
      if (fireOriginSpire) {
        fireOriginSpire.scale.set(1, 0.86 + Math.sin(t * 13) * 0.22, 1)
        fireOriginSpire.rotation.y = t * 2.2
      }
      if (fireLight) {
        const baseIntensity = props.currentFrame ? Math.min(7.5, 2.5 + props.currentFrame.hrrKw / 650) : 3.0
        fireLight.intensity = baseIntensity * (0.9 + Math.sin(t * 17) * 0.12)
      }
    }

    // 60fps alive flame flicker & ceiling smoke billow
    if (cachedFireCells.length && fireOuterInst && fireCoreInst) {
      const n = cachedFireCells.length
      for (let i = 0; i < n; i++) {
        const [fx, fz, inten] = cachedFireCells[i]!
        const s = Math.max(0.28, inten)
        const flicker = 0.86 + 0.24 * Math.sin(t * 9.2 + i * 1.73)
        const flameH = (0.42 + s * 1.38) * flicker
        const flameW = cachedCellSize * (0.85 + s * 0.65)
        tmpDummy.position.set(fx, 0.03, fz)
        tmpDummy.rotation.set(0, ((i * 1.17) + t * 1.4) % (Math.PI * 2), 0)
        tmpDummy.scale.set(flameW, flameH, flameW)
        tmpDummy.updateMatrix()
        fireOuterInst.setMatrixAt(i, tmpDummy.matrix)

        tmpDummy.scale.set(flameW * 0.72, flameH * 0.85, flameW * 0.72)
        tmpDummy.updateMatrix()
        fireCoreInst.setMatrixAt(i, tmpDummy.matrix)
      }
      fireOuterInst.instanceMatrix.needsUpdate = true
      fireCoreInst.instanceMatrix.needsUpdate = true
    }

    if (cachedSmokeCells.length && smokeInst && props.showSmoke) {
      const n = cachedSmokeCells.length
      for (let i = 0; i < n; i++) {
        const [sx, sz, dens] = cachedSmokeCells[i]!
        const wave = 0.05 * Math.sin(t * 2.1 + i * 0.89)
        const sc = cachedCellSize * (1.25 + dens * 1.15) * (1 + wave * 0.4)
        const thick = 0.24 + dens * 0.46
        tmpDummy.position.set(sx, cachedSmokeAltitude + dens * 0.14 + wave, sz)
        tmpDummy.rotation.set(0, ((i * 0.73) + t * 0.25) % (Math.PI * 2), 0)
        tmpDummy.scale.set(sc, thick, sc)
        tmpDummy.updateMatrix()
        smokeInst.setMatrixAt(i, tmpDummy.matrix)
      }
      smokeInst.instanceMatrix.needsUpdate = true
    }

    // Smooth door hinge swing animation
    doorVisualMap.forEach((entry) => {
      if (Math.abs(entry.targetSwing - entry.currentSwing) > 0.004) {
        entry.currentSwing += (entry.targetSwing - entry.currentSwing) * 0.18
      }
      if (entry.sliding) {
        entry.mesh.scale.x = Math.max(0.02, 1 - entry.currentSwing / (Math.PI / 2))
        entry.mesh.position.x = (entry.mesh.geometry as THREE.BoxGeometry).parameters.width * entry.mesh.scale.x / 2
      } else {
        entry.pivot.rotation.y = entry.baseYaw + entry.currentSwing
      }
    })

    // Optional smooth camera follow on selected agent
    if (props.followSelectedAgent && activeAgentFollowPos && camera && controls) {
      const desiredTarget = new THREE.Vector3(
        activeAgentFollowPos.x - structureCenter.x,
        0.9,
        activeAgentFollowPos.z - structureCenter.z,
      )
      const delta = desiredTarget.clone().sub(controls.target)
      const lerpAlpha = lastFollowAgentId !== props.selectedAgentId ? 0.25 : 0.14
      const stepDelta = delta.multiplyScalar(lerpAlpha)
      controls.target.add(stepDelta)
      camera.position.add(stepDelta)
      lastFollowAgentId = props.selectedAgentId
    } else {
      lastFollowAgentId = null
    }

    controls?.update()
    if (renderer && scene && camera) renderer.render(scene, camera)
  }
  animate()

  resizeObserver = new ResizeObserver(() => {
    if (!host.value || !renderer || !camera) return
    const w = Math.max(host.value.clientWidth, 1)
    const h = Math.max(host.value.clientHeight, 1)
    camera.aspect = w / h
    camera.updateProjectionMatrix()
    renderer.setSize(w, h)
  })
  resizeObserver.observe(container)
}

const getNdcFromEvent = (event: PointerEvent): THREE.Vector2 | null => {
  if (!renderer) return null
  const rect = renderer.domElement.getBoundingClientRect()
  if (rect.width <= 0 || rect.height <= 0) return null
  return new THREE.Vector2(
    ((event.clientX - rect.left) / rect.width) * 2 - 1,
    -((event.clientY - rect.top) / rect.height) * 2 + 1,
  )
}

const onPointerMove = (event: PointerEvent): void => {
  if (!renderer || !camera) return
  const ndc = getNdcFromEvent(event)
  if (!ndc) return
  raycaster.setFromCamera(ndc, camera)

  const isPlacementTool = props.workbenchMode === 'drill' && (props.toolMode === 'fire' || props.toolMode === 'add-person')
  if (isPlacementTool && floorHitPlane && reticleGroup && reticleRing) {
    const hits = raycaster.intersectObject(floorHitPlane, false)
    if (hits.length) {
      const localPt = hits[0]!.point
      const wx = localPt.x + structureCenter.x
      const wz = localPt.z + structureCenter.z
      reticleGroup.visible = true
      reticleGroup.position.set(wx, 0, wz)
      ;(reticleRing.material as THREE.MeshBasicMaterial).color.setHex(props.toolMode === 'fire' ? 0xef4444 : 0x38bdf8)
      renderer.domElement.style.cursor = 'crosshair'
      emit('hover-point', { x: Number(wx.toFixed(2)), z: Number(wz.toFixed(2)) })
      return
    }
    reticleGroup.visible = false
    emit('hover-point', null)
  } else if (reticleGroup) {
    reticleGroup.visible = false
  }

  // Hover cursor feedback over 3D agents or structural elements
  const targets: THREE.Object3D[] = []
  if (props.workbenchMode === 'drill' && agentTorsoInst && agentTorsoInst.count > 0) {
    targets.push(agentTorsoInst)
  }
  targets.push(...interactiveMeshes)
  const hits = targets.length ? raycaster.intersectObjects(targets, false) : []
  renderer.domElement.style.cursor = hits.length ? 'pointer' : 'grab'
}

const onPointerLeave = (): void => {
  if (reticleGroup) reticleGroup.visible = false
  emit('hover-point', null)
}

const onPointerDown = (event: PointerEvent): void => {
  downClient = { x: event.clientX, y: event.clientY }
}

const onPointerUp = (event: PointerEvent): void => {
  if (event.button !== 0 || !renderer || !camera) return
  if (Math.hypot(event.clientX - downClient.x, event.clientY - downClient.y) > 5) return
  const ndc = getNdcFromEvent(event)
  if (!ndc) return
  raycaster.setFromCamera(ndc, camera)

  // 1. Placement tools in drill mode (fire / add-person)
  if (props.workbenchMode === 'drill' && (props.toolMode === 'fire' || props.toolMode === 'add-person') && floorHitPlane) {
    const floorHits = raycaster.intersectObject(floorHitPlane, false)
    if (floorHits.length) {
      const worldPt = {
        x: Number((floorHits[0]!.point.x + structureCenter.x).toFixed(2)),
        z: Number((floorHits[0]!.point.z + structureCenter.z).toFixed(2)),
      }
      if (props.toolMode === 'fire') emit('set-fire', worldPt)
      else emit('add-person', worldPt)
      return
    }
  }

  // 2. Check 3D person click first (in drill inspect mode)
  if (props.workbenchMode === 'drill' && props.toolMode === 'inspect' && agentTorsoInst && agentHeadInst && agentTorsoInst.count > 0) {
    const agentHits = raycaster.intersectObjects([agentTorsoInst, agentHeadInst], false)
    if (agentHits.length && typeof agentHits[0]!.instanceId === 'number') {
      const aid = renderedAgentIds[agentHits[0]!.instanceId]
      if (aid) {
        emit('select-agent', aid)
        return
      }
    }
  }

  // 3. Door / Window / Furniture mesh hits
  if (!interactiveMeshes.length) return
  const hits = raycaster.intersectObjects(interactiveMeshes, false)
  if (!hits.length) return
  const meta = hits[0]!.object.userData as { kind?: string; id?: string }
  if (props.workbenchMode === 'drill') {
    if (props.toolMode === 'block-door' && meta.kind === 'door' && meta.id) {
      emit('toggle-door', meta.id)
      return
    }
    if (props.toolMode === 'toggle-window' && meta.kind === 'window' && meta.id) {
      emit('toggle-window', meta.id)
      return
    }
  }

  if (meta.kind === 'window' && meta.id) emit('select-window', meta.id)
  else if (meta.kind === 'zone' && meta.id) emit('select-zone', meta.id)
  else if (meta.kind === 'door' && meta.id) emit('select-door', meta.id)
}

watch(
  () => [
    props.model,
    props.furnitureMode,
    props.cutawayWalls,
    props.wallOpacity,
    props.highlightWindows,
    props.model?.semantic && isSemanticModelV2(props.model.semantic) ? props.model.semantic.plan?.windows : undefined,
    props.model?.semantic && isSemanticModelV2(props.model.semantic) ? props.model.semantic.plan?.combustibles : undefined,
    props.model?.semantic && isSemanticModelV2(props.model.semantic) ? props.model.semantic.plan?.walls : undefined,
  ],
  () => rebuildStructureContent(),
  { deep: true },
)

watch(
  () => [
    props.workbenchMode,
    props.blockedDoorIds,
    props.escapableWindowIds,
    props.selectedDoorId,
    props.selectedWindowId,
    props.selectedZoneId,
    props.currentFrame,
  ],
  () => syncElementHighlights(),
  { deep: true },
)

watch(
  () => [
    props.workbenchMode,
    props.fireOrigin,
    props.occupants,
    props.currentFrame,
    props.nextFrame,
    props.interpAlpha,
    props.currentFrameIndex,
    props.selectedAgentId,
    props.showSmoke,
    props.showFlow,
    props.cutawayWalls,
  ],
  () => syncSimulationVisuals(),
)

watch(() => props.showGrid, () => {
  if (gridHelper) gridHelper.visible = props.showGrid
})

onMounted(() => {
  initScene()
  rebuildStructureContent()
})

onBeforeUnmount(() => {
  window.cancelAnimationFrame(animFrame)
  resizeObserver?.disconnect()
  if (structureRoot) disposeObject(structureRoot)
  if (simRoot) disposeObject(simRoot)
  if (gridHelper && scene) {
    scene.remove(gridHelper)
    gridHelper.geometry.dispose()
  }
  controls?.dispose()
  renderer?.dispose()
  renderer?.domElement.remove()
})

defineExpose({ resetView, setTopView, focusPoint3D, focusFireOrigin })
</script>

<template>
  <div
    ref="host"
    class="sim3d-host"
    @pointermove="onPointerMove"
    @pointerleave="onPointerLeave"
    @pointerdown="onPointerDown"
    @pointerup="onPointerUp"
  >
    <div class="hud-badge">
      <i :class="{ active: Boolean(currentFrame) }" />
      <span v-if="workbenchMode === 'drill'">
        {{ toolMode === 'fire' ? '点击三维地板设置起火点 · 右键平移 / 滚轮缩放'
          : toolMode === 'add-person' ? '点击三维地板投放疏散人员'
            : toolMode === 'block-door' ? '点击三维门体切换封堵/通行状态'
              : toolMode === 'toggle-window' ? '点击三维外窗切换可破窗逃生'
                : '三维演练视口 · 拖拽旋转 / 点击人员或门窗追踪详情' }}
      </span>
      <span v-else>三维建模核验 · 拖拽旋转 / 滚轮缩放 / 点击门窗家具飞镜核对</span>
    </div>
  </div>
</template>

<style scoped>
.sim3d-host { position: relative; width: 100%; height: 100%; min-height: 300px; overflow: hidden; background: #071525; }
.sim3d-host :deep(canvas) { display: block; width: 100%; height: 100%; }
.hud-badge {
  position: absolute;
  left: 14px;
  top: 12px;
  z-index: 3;
  max-width: calc(100% - 28px);
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 6px 11px;
  border: 1px solid rgba(56, 189, 248, 0.32);
  border-radius: 6px;
  background: rgba(11, 24, 42, 0.85);
  color: #cbd5e1;
  font: 500 11px var(--font-mono);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  pointer-events: none;
}
.hud-badge i { width: 7px; height: 7px; border-radius: 50%; background: #34d399; flex-shrink: 0; }
.hud-badge i.active { background: #f97316; box-shadow: 0 0 8px #f97316; }
</style>

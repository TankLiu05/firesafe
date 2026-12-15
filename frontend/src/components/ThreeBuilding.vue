<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js'
import type {
  BuildingModel,
  DrawingSegment,
  SemanticBox,
  SemanticBuildingModel,
  SemanticBuildingModelV2,
  SemanticDoor,
  SemanticFloor,
  SemanticLeaf,
  SemanticWindow,
} from '../types/building-model'
import { isSemanticModelV2 } from '../types/building-model'

interface BoxLike {
  position: { x: number; y: number; z: number }
  dimensions: { width: number; height: number; depth: number }
  rotationY: number
}

const props = withDefaults(defineProps<{
  floor?: number
  exploded?: boolean
  showRoute?: boolean
  showGrid?: boolean
  panMode?: boolean
  model?: BuildingModel | null
}>(), { floor: 0, exploded: false, showRoute: false, showGrid: true, panMode: false, model: null })

const host = ref<HTMLDivElement>()
const SCENE_BG = 0x06152b
const Y_AXIS = new THREE.Vector3(0, 1, 0)

let renderer: THREE.WebGLRenderer | undefined
let scene: THREE.Scene | undefined
let camera: THREE.PerspectiveCamera | undefined
let controls: OrbitControls | undefined
let frame = 0
let contentRoot: THREE.Group | null = null
let demoGroups: THREE.Group[] = []
let gridHelper: THREE.GridHelper | null = null
let routeObject: THREE.Line | null = null
let sunLight: THREE.DirectionalLight | undefined
let fillLight: THREE.DirectionalLight | undefined
let fitTarget: THREE.Object3D | THREE.Box3 | null = null
let resizeObserver: ResizeObserver | undefined

const semantic = computed(() => props.model?.semantic ?? null)
const hasElevators = computed(() => Boolean(isSemanticModelV2(semantic.value) && (semantic.value.elevators?.length ?? 0) > 0))
const hasStairs = computed(() => Boolean(isSemanticModelV2(semantic.value) && (semantic.value.stairs?.length ?? 0) > 0))
const hasExitDoors = computed(() => Boolean(semantic.value?.doors.some((door) => (door as SemanticDoor).isExit)))
const statusMain = computed(() => {
  if (props.model?.semantic) {
    const model = props.model.semantic
    const prefix = isSemanticModelV2(model) ? 'SEMANTIC MODEL V2' : 'SEMANTIC MODEL'
    return `${prefix} / ${model.metadata.wallCenterlines} WALLS`
  }
  if (props.model) return `${props.model.source.fileType.toUpperCase()} / ${props.model.stats.segments} SEGMENTS`
  return 'FS-EDU / 2,860 m²'
})
const statusDetail = computed(() => {
  const model = props.model?.semantic
  if (model) {
    const v2 = isSemanticModelV2(model)
    const floorCount = v2 ? model.floors.length : 1
    const ratio = Number(model.source.scaleToMeters.toFixed(4))
    return `REAL METRIC · ${model.metadata.roomCount} ROOMS · ${floorCount} FLOOR · 1u=${ratio}m`
  }
  if (props.model) return 'PREVIEW EXTRUSION · 30 m SPAN'
  return '3 FLOORS · 12 ROOMS · DEMO'
})
const floorLabel = computed(() => {
  if (!props.model) return ['F3 · 教学空间', 'F2 · 火灾推演层', 'F1 · 首层疏散区']
  const model = props.model.semantic
  if (model && isSemanticModelV2(model)) {
    return [`F1 · 上传图纸生成层 · ${model.metadata.roomCount} 房间 · ${model.floors.length} 地面`]
  }
  return ['F1 · 上传图纸生成层']
})

// ---------------------------------------------------------------- geometry utils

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
  geometries.forEach((geometry) => geometry.dispose())
  if (!merged) return null
  merged.computeBoundingSphere()
  const mesh = new THREE.Mesh(merged, material)
  mesh.castShadow = castShadow
  mesh.receiveShadow = true
  return mesh
}

const makeMaterials = () => ({
  outerWall: new THREE.MeshStandardMaterial({ color: 0x7fa8c4, roughness: 0.72, metalness: 0.06 }),
  innerWall: new THREE.MeshStandardMaterial({
    color: 0x5d86a3, roughness: 0.8, metalness: 0.04, transparent: true, opacity: 0.94,
  }),
  floor: new THREE.MeshStandardMaterial({ color: 0x142f47, roughness: 0.92, metalness: 0.08 }),
  door: new THREE.MeshStandardMaterial({ color: 0xb07d52, roughness: 0.66, metalness: 0.02 }),
  frame: new THREE.MeshStandardMaterial({ color: 0x3b5972, roughness: 0.55, metalness: 0.2 }),
  elevatorFrame: new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.36, metalness: 0.62 }),
  elevatorCabin: new THREE.MeshStandardMaterial({ color: 0x8ea3b8, roughness: 0.28, metalness: 0.68 }),
  elevatorDoor: new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.2, metalness: 0.82 }),
  elevatorAccent: new THREE.MeshStandardMaterial({ color: 0xf59e0b, emissive: 0x78350f, roughness: 0.35, metalness: 0.28 }),
  elevatorEdge: new THREE.LineBasicMaterial({ color: 0xfbbf24, transparent: true, opacity: 0.78 }),
  stairStep: new THREE.MeshStandardMaterial({ color: 0xcbd5e1, roughness: 0.65, metalness: 0.1 }),
  stairRail: new THREE.MeshStandardMaterial({ color: 0x10b981, emissive: 0x064e3b, roughness: 0.35, metalness: 0.3 }),
  stairEdge: new THREE.LineBasicMaterial({ color: 0x34d399, transparent: true, opacity: 0.65 }),
  glass: new THREE.MeshPhysicalMaterial({
    color: 0x9fd8f2, transparent: true, opacity: 0.42, roughness: 0.14, transmission: 0.35, metalness: 0.05,
  }),
  furniture: new THREE.MeshStandardMaterial({ color: 0x6b8298, roughness: 0.85 }),
  edge: new THREE.LineBasicMaterial({ color: 0xaee0f5, transparent: true, opacity: 0.32 }),
  device: new THREE.MeshStandardMaterial({ color: 0xef5368, emissive: 0x3d0a12, roughness: 0.5 }),
  exit: new THREE.MeshBasicMaterial({ color: 0x22f4b5 }),
  vector: new THREE.MeshStandardMaterial({ color: 0x6ccfee, transparent: true, opacity: 0.6, roughness: 0.45 }),
  floorGlass: new THREE.MeshPhysicalMaterial({
    color: 0x155a78, transparent: true, opacity: 0.35, roughness: 0.2, metalness: 0.2, side: THREE.DoubleSide,
  }),
  demoWall: new THREE.MeshStandardMaterial({
    color: 0x3cc4ef, emissive: 0x092f46, transparent: true, opacity: 0.72, roughness: 0.32,
  }),
  roof: new THREE.MeshStandardMaterial({ color: 0x153856, metalness: 0.62, roughness: 0.35 }),
})

const disposeObject = (object: THREE.Object3D): void => {
  object.traverse((child) => {
    if (child instanceof THREE.Mesh) {
      child.geometry.dispose()
      const material = child.material
      if (Array.isArray(material)) material.forEach((item) => item.dispose())
      else material.dispose()
    } else if (child instanceof THREE.LineSegments || child instanceof THREE.Line) {
      child.geometry.dispose()
      if (child.material instanceof THREE.Material) child.material.dispose()
    }
  })
}

// ---------------------------------------------------------------------- camera

const updateGrid = (maxDim: number): void => {
  if (!scene) return
  const size = Math.max(12, Math.ceil((maxDim * 1.8) / 5) * 5)
  const divisions = Math.min(140, Math.max(12, Math.round(size)))
  if (gridHelper) {
    scene.remove(gridHelper)
    gridHelper.geometry.dispose()
    const material = gridHelper.material
    if (Array.isArray(material)) material.forEach((item) => item.dispose())
    else material.dispose()
  }
  gridHelper = new THREE.GridHelper(size, divisions, 0x1b9cc4, 0x0f2b44)
  gridHelper.position.y = -0.02
  gridHelper.visible = props.showGrid
  scene.add(gridHelper)
}

const fitCamera = (target: THREE.Object3D | THREE.Box3): void => {
  if (!camera || !controls || !scene) return
  const box = target instanceof THREE.Box3 ? target : new THREE.Box3().setFromObject(target)
  if (box.isEmpty()) return
  const size = box.getSize(new THREE.Vector3())
  const center = box.getCenter(new THREE.Vector3())
  const maxDim = Math.max(size.x, size.y, size.z, 1)

  camera.near = Math.max(0.05, maxDim / 2000)
  camera.far = maxDim * 120
  const verticalHalfFov = THREE.MathUtils.degToRad(camera.fov) / 2
  const horizontalHalfFov = Math.atan(Math.tan(verticalHalfFov) * camera.aspect)
  const limitingHalfFov = Math.min(verticalHalfFov, horizontalHalfFov)
  const distance = Math.max(0.5, size.length() / 2) / Math.sin(limitingHalfFov) * 1.15
  const direction = new THREE.Vector3(0.62, 0.72, 0.92).normalize()

  // Clear leftover pan and rotation damping before assigning the fitted view.
  const damping = controls.enableDamping
  controls.enableDamping = false
  controls.update()
  camera.position.copy(center).addScaledVector(direction, distance)
  camera.updateProjectionMatrix()

  controls.target.copy(center)
  controls.minDistance = Math.max(0.4, maxDim * 0.01)
  controls.maxDistance = Math.max(maxDim * 6, distance * 2)
  controls.maxPolarAngle = Math.PI / 2.02
  controls.update()
  controls.enableDamping = damping

  scene.fog = new THREE.Fog(
    SCENE_BG,
    Math.max(maxDim * 2.6, distance + maxDim),
    Math.max(maxDim * 10, distance + maxDim * 3),
  )
  updateGrid(maxDim)

  if (sunLight) {
    sunLight.position.set(center.x + maxDim * 0.7, center.y + maxDim * 1.1, center.z + maxDim * 0.5)
    sunLight.target.position.copy(center)
    sunLight.target.updateMatrixWorld()
    const shadow = sunLight.shadow.camera
    shadow.left = -maxDim
    shadow.right = maxDim
    shadow.top = maxDim
    shadow.bottom = -maxDim
    shadow.near = 0.1
    shadow.far = maxDim * 5
    shadow.updateProjectionMatrix()
    sunLight.shadow.bias = -0.0005
  }
  if (fillLight) {
    fillLight.position.set(center.x - maxDim * 0.8, center.y + maxDim * 0.4, center.z - maxDim * 0.6)
  }
  fitTarget = target
}

const resetView = (): void => {
  if (fitTarget) fitCamera(fitTarget)
}

const applyDragMode = (): void => {
  if (!controls) return
  controls.mouseButtons.LEFT = props.panMode ? THREE.MOUSE.PAN : THREE.MOUSE.ROTATE
  controls.touches.ONE = props.panMode ? THREE.TOUCH.PAN : THREE.TOUCH.ROTATE
}

// -------------------------------------------------------------- content builders

const isOuterWall = (box: SemanticBox, bounds: SemanticBuildingModel['bounds']): boolean => {
  if (typeof box.isOuter === 'boolean') return box.isOuter
  const margin = Math.max(box.dimensions.depth, 0.5)
  return Math.min(
    Math.abs(box.position.x - bounds.minX),
    Math.abs(box.position.x - bounds.maxX),
    Math.abs(box.position.z - bounds.minZ),
    Math.abs(box.position.z - bounds.maxZ),
  ) <= margin
}

const buildSemanticModel = (model: SemanticBuildingModel): void => {
  if (!scene) return
  const materials = makeMaterials()
  const root = new THREE.Group()
  const bounds = model.bounds
  const centerX = (bounds.minX + bounds.maxX) / 2
  const centerZ = (bounds.minZ + bounds.maxZ) / 2
  root.position.set(-centerX, 0, -centerZ)

  const outerBoxes: SemanticBox[] = []
  const innerBoxes: SemanticBox[] = []
  model.walls.forEach((box) => {
    if (box.disabled) return
    ;(isOuterWall(box, bounds) ? outerBoxes : innerBoxes).push(box)
  })

  const outerMesh = mergeBoxes(outerBoxes, materials.outerWall)
  if (outerMesh) {
    root.add(outerMesh)
    const edges = new THREE.LineSegments(new THREE.EdgesGeometry(outerMesh.geometry, 24), materials.edge)
    root.add(edges)
  }
  const innerMesh = mergeBoxes(innerBoxes, materials.innerWall)
  if (innerMesh) root.add(innerMesh)

  const leafBoxes = model.doors
    .filter((door) => 'leaf' in door && Boolean(door.leaf))
    .map((door) => (door as SemanticDoor).leaf as SemanticLeaf)
  const plainDoors = model.doors.filter((door) => !('leaf' in door && door.leaf))
  const leafMesh = mergeBoxes(leafBoxes, materials.door)
  if (leafMesh) root.add(leafMesh)
  if (plainDoors.length) {
    // v1 payloads (no leaf) still need the plain door panel.
    const plain = mergeBoxes(plainDoors, materials.door)
    if (plain) root.add(plain)
  }

  // Build door jambs and window frames/sills so openings read clearly in 3D.
  const frameBoxes: BoxLike[] = []
  const addOpeningFrame = (box: BoxLike, frameThickness: number, includeBottom: boolean, includeMullion: boolean) => {
    const ux = Math.cos(box.rotationY)
    const uz = -Math.sin(box.rotationY)
    const halfW = Math.max(0.05, box.dimensions.width / 2 - frameThickness / 2)
    const halfH = Math.max(0.05, box.dimensions.height / 2 - frameThickness / 2)
    const depth = Math.max(box.dimensions.depth + 0.03, 0.08)
    frameBoxes.push(
      { position: { x: box.position.x - ux * halfW, y: box.position.y, z: box.position.z - uz * halfW }, dimensions: { width: frameThickness, height: box.dimensions.height, depth }, rotationY: box.rotationY },
      { position: { x: box.position.x + ux * halfW, y: box.position.y, z: box.position.z + uz * halfW }, dimensions: { width: frameThickness, height: box.dimensions.height, depth }, rotationY: box.rotationY },
      { position: { x: box.position.x, y: box.position.y + halfH, z: box.position.z }, dimensions: { width: box.dimensions.width, height: frameThickness, depth }, rotationY: box.rotationY },
    )
    if (includeBottom) {
      frameBoxes.push({ position: { x: box.position.x, y: box.position.y - halfH, z: box.position.z }, dimensions: { width: box.dimensions.width, height: frameThickness, depth: depth + 0.03 }, rotationY: box.rotationY })
    }
    if (includeMullion && box.dimensions.width >= 1.2) {
      frameBoxes.push({ position: { x: box.position.x, y: box.position.y, z: box.position.z }, dimensions: { width: frameThickness * 0.85, height: box.dimensions.height, depth: depth * 0.85 }, rotationY: box.rotationY })
    }
  }
  model.doors.forEach((door) => addOpeningFrame(door, 0.045, false, false))
  ;(model.windows as SemanticWindow[]).forEach((win) => addOpeningFrame(win, 0.045, true, true))
  const frameMesh = mergeBoxes(frameBoxes, materials.frame)
  if (frameMesh) root.add(frameMesh)

  const exitSignBoxes: BoxLike[] = []
  ;(model.doors as SemanticDoor[]).forEach((door) => {
    if (!door.isExit) return
    exitSignBoxes.push(
      {
        position: { x: door.position.x, y: door.dimensions.height + 0.08, z: door.position.z },
        dimensions: { width: Math.min(door.dimensions.width * 0.72, 0.9), height: 0.11, depth: 0.12 },
        rotationY: door.rotationY,
      },
      {
        position: { x: door.position.x, y: 0.018, z: door.position.z },
        dimensions: { width: door.dimensions.width, height: 0.02, depth: 0.24 },
        rotationY: door.rotationY,
      },
    )
  })
  const exitSignMesh = mergeBoxes(exitSignBoxes, materials.exit, false)
  if (exitSignMesh) root.add(exitSignMesh)

  const windowMesh = mergeBoxes(model.windows as SemanticWindow[], materials.glass, false)
  if (windowMesh) root.add(windowMesh)

  const elevators = isSemanticModelV2(model) ? (model.elevators ?? []) : []
  if (elevators.length) {
    const shaftFrameBoxes: BoxLike[] = []
    const cabinBoxes: BoxLike[] = []
    const doorBoxes: BoxLike[] = []
    const accentBoxes: BoxLike[] = []

    const localBox = (
      el: NonNullable<SemanticBuildingModelV2['elevators']>[number],
      lx: number,
      ly: number,
      lz: number,
      width: number,
      height: number,
      depth: number,
      extraYaw = 0,
    ): BoxLike => {
      const cos = Math.cos(el.rotationY)
      const sin = Math.sin(el.rotationY)
      return {
        position: {
          x: el.position.x + lx * cos + lz * sin,
          y: ly,
          z: el.position.z - lx * sin + lz * cos,
        },
        dimensions: { width, height, depth },
        rotationY: el.rotationY + extraYaw,
      }
    }

    elevators.forEach((el) => {
      const w = Math.max(0.8, el.dimensions.width)
      const d = Math.max(0.8, el.dimensions.depth)
      const h = Math.max(2.0, el.dimensions.height)
      const hw = w / 2
      const hd = d / 2
      const post = 0.065

      // 4 vertical steel shaft corner posts + top perimeter ring beams
      ;[
        [-hw + post / 2, -hd + post / 2],
        [hw - post / 2, -hd + post / 2],
        [hw - post / 2, hd - post / 2],
        [-hw + post / 2, hd - post / 2],
      ].forEach(([px, pz]) => {
        shaftFrameBoxes.push(localBox(el, px, h / 2, pz, post, h, post))
      })
      shaftFrameBoxes.push(
        localBox(el, 0, h - post / 2, -hd + post / 2, w, post, post),
        localBox(el, 0, h - post / 2, hd - post / 2, w, post, post),
        localBox(el, -hw + post / 2, h - post / 2, 0, post, post, d),
        localBox(el, hw - post / 2, h - post / 2, 0, post, post, d),
      )

      // Rear counterweight column (+Z)
      const cwW = Math.min(w * 0.56, 1.1)
      const cwD = 0.14
      const cwH = h * 0.68
      shaftFrameBoxes.push(localBox(el, 0, cwH / 2 + 0.08, hd - cwD / 2 - 0.04, cwW, cwH, cwD))

      // Inner brushed stainless-steel cabin
      const cabW = Math.max(0.55, w - 0.2)
      const cabD = Math.max(0.55, d - 0.34)
      const cabH = h * 0.84
      const cabZ = -0.06
      cabinBoxes.push(localBox(el, 0, cabH / 2, cabZ, cabW, cabH, cabD))

      // Front center-opening sliding metallic doors (-Z)
      const doorTotalW = Math.min(cabW * 0.72, 1.15)
      const leafW = doorTotalW / 2 - 0.015
      const doorH = Math.min(cabH * 0.9, 2.1)
      const doorZ = cabZ - cabD / 2 - 0.025
      doorBoxes.push(
        localBox(el, -(leafW / 2 + 0.012), doorH / 2, doorZ, leafW, doorH, 0.045),
        localBox(el, leafW / 2 + 0.012, doorH / 2, doorZ, leafW, doorH, 0.045),
      )

      // Amber fire-warning lintel indicator + iconic roof X crossbars
      accentBoxes.push(localBox(el, 0, doorH + 0.06, doorZ, doorTotalW + 0.06, 0.07, 0.06))
      const diagLen = Math.hypot(cabW - 0.08, cabD - 0.08)
      const diagAngle = Math.atan2(cabD - 0.08, cabW - 0.08)
      accentBoxes.push(
        localBox(el, 0, cabH + 0.035, cabZ, diagLen, 0.055, 0.065, diagAngle),
        localBox(el, 0, cabH + 0.035, cabZ, diagLen, 0.055, 0.065, -diagAngle),
      )
    })

    const frameMesh = mergeBoxes(shaftFrameBoxes, materials.elevatorFrame)
    if (frameMesh) root.add(frameMesh)
    const cabinMesh = mergeBoxes(cabinBoxes, materials.elevatorCabin)
    if (cabinMesh) {
      root.add(cabinMesh)
      root.add(new THREE.LineSegments(new THREE.EdgesGeometry(cabinMesh.geometry, 24), materials.elevatorEdge))
    }
    const doorMesh = mergeBoxes(doorBoxes, materials.elevatorDoor)
    if (doorMesh) root.add(doorMesh)
    const accentMesh = mergeBoxes(accentBoxes, materials.elevatorAccent, false)
    if (accentMesh) root.add(accentMesh)
  }

  const stairs = isSemanticModelV2(model) ? (model.stairs ?? []) : []
  if (stairs.length) {
    const stepBoxes: BoxLike[] = []
    const railBoxes: BoxLike[] = []

    const stairBox = (
      st: NonNullable<SemanticBuildingModelV2['stairs']>[number],
      lx: number,
      ly: number,
      lz: number,
      width: number,
      height: number,
      depth: number,
      extraYaw = 0,
    ): BoxLike => {
      const cos = Math.cos(st.rotationY)
      const sin = Math.sin(st.rotationY)
      return {
        position: {
          x: st.position.x + lx * cos + lz * sin,
          y: ly,
          z: st.position.z - lx * sin + lz * cos,
        },
        dimensions: { width, height, depth },
        rotationY: st.rotationY + extraYaw,
      }
    }

    stairs.forEach((st) => {
      const w = Math.max(0.8, st.dimensions.width)
      const d = Math.max(1.2, st.dimensions.depth)
      const h = Math.max(2.0, st.dimensions.height)
      const hw = w / 2
      const hd = d / 2
      const flights = Math.max(1, Math.min(2, st.flights || 2))
      const landing = Math.min(Math.max(0.6, st.landingDepth || 1.2), d * 0.55)
      const well = flights >= 2 ? Math.max(0.05, st.wellGap ?? 0.06) : 0
      const flightW = flights >= 2 ? Math.max(0.4, (w - well) / 2) : w
      const runDepth = Math.max(0.8, d - landing)
      const midY = flights >= 2 ? h / 2 : h
      const steps1 = Math.max(2, (st.stepsFirst || 9) - 1)
      const tread1 = runDepth / steps1
      const rise1 = midY / steps1
      const leftX = flights >= 2 ? -hw + flightW / 2 : 0

      // Lower flight rising from +Z (entrance) to mid-landing (-Z + landing)
      for (let i = 0; i < steps1; i += 1) {
        const topY = (i + 1) * rise1
        const stepH = Math.min(topY, Math.max(rise1 * 1.45, 0.24))
        const lz = hd - (i + 0.5) * tread1
        stepBoxes.push(stairBox(st, leftX, topY - stepH / 2, lz, flightW, stepH, tread1 * 1.04))
      }

      // Mid-landing (or upper landing for single-flight)
      const slabThickness = 0.14
      stepBoxes.push(stairBox(st, 0, midY - slabThickness / 2, -hd + landing / 2, w, slabThickness, landing))

      if (flights >= 2) {
        const steps2 = Math.max(2, (st.stepsSecond || st.stepsFirst || 9) - 1)
        const tread2 = runDepth / steps2
        const rise2 = (h - midY) / steps2
        const rightX = hw - flightW / 2
        // Upper flight rising from mid-landing to top (+Z)
        for (let i = 0; i < steps2; i += 1) {
          const topY = midY + (i + 1) * rise2
          const stepH = Math.max(rise2 * 1.45, 0.24)
          const lz = -hd + landing + (i + 0.5) * tread2
          stepBoxes.push(stairBox(st, rightX, topY - stepH / 2, lz, flightW, stepH, tread2 * 1.04))
        }

        // Center stairwell balustrades + handrails
        const postH = 0.92
        const postCount = 4
        for (let p = 0; p < postCount; p += 1) {
          const t = p / (postCount - 1)
          const pz = hd - t * runDepth
          const yBase1 = t * midY
          const yBase2 = h - t * (h - midY)
          railBoxes.push(
            stairBox(st, -well / 2, yBase1 + postH / 2, pz, 0.04, postH, 0.04),
            stairBox(st, well / 2, yBase2 + postH / 2, pz, 0.04, postH, 0.04),
          )
        }
        // Landing safety rail along back wall edge
        railBoxes.push(
          stairBox(st, 0, midY + postH, -hd + 0.05, w - 0.12, 0.05, 0.05),
          stairBox(st, -hw + 0.08, midY + postH / 2, -hd + 0.05, 0.04, postH, 0.04),
          stairBox(st, hw - 0.08, midY + postH / 2, -hd + 0.05, 0.04, postH, 0.04),
        )
        // Emerald escape threshold marker on first entrance step
        railBoxes.push(stairBox(st, leftX, 0.03, hd - 0.03, flightW * 0.88, 0.04, 0.06))
      }
    })

    const stepMesh = mergeBoxes(stepBoxes, materials.stairStep)
    if (stepMesh) {
      root.add(stepMesh)
      root.add(new THREE.LineSegments(new THREE.EdgesGeometry(stepMesh.geometry, 24), materials.stairEdge))
    }
    const railMesh = mergeBoxes(railBoxes, materials.stairRail, false)
    if (railMesh) root.add(railMesh)
  }

  const floors: SemanticFloor[] = isSemanticModelV2(model)
    ? model.floors
    : [{
        type: 'floor',
        position: { x: centerX, y: 0, z: centerZ },
        dimensions: { width: Math.max(0.1, bounds.maxX - bounds.minX), depth: Math.max(0.1, bounds.maxZ - bounds.minZ) },
      }]
  floors.forEach((floor) => {
    const geometry = new THREE.PlaneGeometry(Math.max(0.1, floor.dimensions.width), Math.max(0.1, floor.dimensions.depth))
    const mesh = new THREE.Mesh(geometry, materials.floor)
    mesh.rotation.x = -Math.PI / 2
    mesh.position.set(floor.position.x, 0.01, floor.position.z)
    mesh.receiveShadow = true
    root.add(mesh)
  })

  // Take structural bounds before adding decorative objects outside the floor plan.
  const structureBounds = new THREE.Box3().setFromObject(root)
  const furniture = model.furniture ?? []
  if (furniture.length) {
    const furnitureMesh = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), materials.furniture, furniture.length)
    const dummy = new THREE.Object3D()
    furniture.forEach((box, index) => {
      dummy.position.set(box.position.x, box.position.y, box.position.z)
      dummy.rotation.set(0, box.rotationY, 0)
      dummy.scale.set(Math.max(0.02, box.dimensions.width), Math.max(0.02, box.dimensions.height), Math.max(0.02, box.dimensions.depth))
      dummy.updateMatrix()
      furnitureMesh.setMatrixAt(index, dummy.matrix)
    })
    furnitureMesh.instanceMatrix.needsUpdate = true
    furnitureMesh.castShadow = true
    furnitureMesh.receiveShadow = true
    root.add(furnitureMesh)
  }

  contentRoot = root
  scene.add(root)
  fitCamera(structureBounds.isEmpty() ? root : structureBounds)
}

const buildFlatModel = (model: BuildingModel): void => {
  if (!scene) return
  const materials = makeMaterials()
  const root = new THREE.Group()
  const sourceMax = Math.max(model.canvas.width, model.canvas.height, 1)
  const scale = 30 / sourceMax // fallback preview: fit the drawing into a ~30 m span
  const styleByKind: Record<DrawingSegment['kind'], { height: number; thickness: number; material: THREE.Material }> = {
    wall: { height: 2.85, thickness: 0.12, material: materials.outerWall },
    door: { height: 2.05, thickness: 0.09, material: materials.door },
    window: { height: 2.05, thickness: 0.09, material: materials.glass },
    exit: { height: 1.2, thickness: 0.12, material: materials.exit },
    device: { height: 0.58, thickness: 0.1, material: materials.device },
    vector: { height: 0.12, thickness: 0.045, material: materials.vector },
  }
  const buckets = new Map<string, { boxes: BoxLike[]; material: THREE.Material }>()
  model.segments.forEach((line) => {
    const dx = (line.end.x - line.start.x) * scale
    const dz = (line.end.y - line.start.y) * scale
    const length = Math.hypot(dx, dz)
    if (length < 0.05) return
    const style = styleByKind[line.kind] ?? styleByKind.vector
    const bucket = buckets.get(line.kind) ?? { boxes: [], material: style.material }
    bucket.boxes.push({
      position: {
        x: ((line.start.x + line.end.x) / 2 - model.canvas.width / 2) * scale,
        y: style.height / 2,
        z: ((line.start.y + line.end.y) / 2 - model.canvas.height / 2) * scale,
      },
      dimensions: { width: length, height: style.height, depth: style.thickness },
      rotationY: -Math.atan2(dz, dx),
    })
    buckets.set(line.kind, bucket)
  })
  buckets.forEach((bucket) => {
    const mesh = mergeBoxes(bucket.boxes, bucket.material)
    if (mesh) root.add(mesh)
  })

  const floorPlane = new THREE.Mesh(
    new THREE.PlaneGeometry(Math.max(1, model.canvas.width * scale), Math.max(1, model.canvas.height * scale)),
    materials.floor,
  )
  floorPlane.rotation.x = -Math.PI / 2
  floorPlane.position.y = 0.005
  floorPlane.receiveShadow = true
  root.add(floorPlane)

  contentRoot = root
  scene.add(root)
  fitCamera(root)
}

const buildDemoScene = (): void => {
  if (!scene) return
  const materials = makeMaterials()
  const root = new THREE.Group()
  demoGroups = []
  routeObject = null

  const base = new THREE.Mesh(new THREE.BoxGeometry(24.4, 0.3, 15.4), new THREE.MeshStandardMaterial({ color: 0x0d2948, metalness: 0.3, roughness: 0.6 }))
  base.position.y = 0.15
  base.receiveShadow = true
  root.add(base)

  for (let level = 0; level < 3; level += 1) {
    const group = new THREE.Group()
    group.userData.baseY = 0.3 + level * 4.1
    group.position.y = group.userData.baseY

    const floorMesh = new THREE.Mesh(new THREE.BoxGeometry(23.6, 0.18, 14.6), materials.floor)
    floorMesh.position.y = 0.09
    floorMesh.receiveShadow = true
    group.add(floorMesh)

    const shell = materials.floorGlass
    const shellMeshes = [
      new THREE.Mesh(new THREE.BoxGeometry(24, 3.5, 0.18), shell),
      new THREE.Mesh(new THREE.BoxGeometry(24, 3.5, 0.18), shell),
      new THREE.Mesh(new THREE.BoxGeometry(0.18, 3.5, 15), shell),
      new THREE.Mesh(new THREE.BoxGeometry(0.18, 3.5, 15), shell),
    ]
    shellMeshes[0].position.set(0, 1.85, -7.4)
    shellMeshes[1].position.set(0, 1.85, 7.4)
    shellMeshes[2].position.set(-12, 1.85, 0)
    shellMeshes[3].position.set(12, 1.85, 0)
    shellMeshes.forEach((mesh) => {
      mesh.castShadow = true
      mesh.receiveShadow = true
      group.add(mesh)
    })

    const innerA = new THREE.Mesh(new THREE.BoxGeometry(0.15, 3.2, 15), materials.demoWall)
    innerA.position.set(-4.2, 1.7, 0)
    const innerB = innerA.clone()
    innerB.position.x = 4.2
    const cross = new THREE.Mesh(new THREE.BoxGeometry(24, 3.2, 0.12), materials.demoWall)
    cross.position.y = 1.7
    group.add(innerA, innerB, cross)

    const edge = new THREE.LineSegments(
      new THREE.EdgesGeometry(new THREE.BoxGeometry(24, 3.5, 15)),
      new THREE.LineBasicMaterial({ color: 0x40cdf5, transparent: true, opacity: 0.5 }),
    )
    edge.position.y = 1.85
    group.add(edge)

    root.add(group)
    demoGroups.push(group)
  }

  const roof = new THREE.Mesh(new THREE.BoxGeometry(24.5, 0.3, 15.5), materials.roof)
  roof.position.y = 12.65
  root.add(roof)

  ;[-8, 8].forEach((x) => {
    const sign = new THREE.Mesh(new THREE.BoxGeometry(2.1, 0.8, 0.08), materials.exit)
    sign.position.set(x, 1.7, 7.68)
    root.add(sign)
  })

  const routeGeometry = new THREE.BufferGeometry().setFromPoints([
    new THREE.Vector3(0, 4.5, -2), new THREE.Vector3(-5, 4.5, 0), new THREE.Vector3(-8, 4.5, 3), new THREE.Vector3(-8, 0.4, 7.8),
  ])
  routeObject = new THREE.Line(routeGeometry, new THREE.LineBasicMaterial({ color: 0x33ffb5 }))
  routeObject.visible = props.showRoute
  root.add(routeObject)

  contentRoot = root
  scene.add(root)
  fitCamera(root)
}

// ------------------------------------------------------------------ scene setup

const buildScene = (): void => {
  if (!host.value) return
  scene = new THREE.Scene()
  scene.background = new THREE.Color(SCENE_BG)
  scene.fog = new THREE.Fog(SCENE_BG, 90, 400)

  camera = new THREE.PerspectiveCamera(42, Math.max(1, host.value.clientWidth) / Math.max(1, host.value.clientHeight), 0.1, 1000)
  camera.position.set(22, 22, 30)

  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true })
  renderer.setSize(host.value.clientWidth, host.value.clientHeight)
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = THREE.PCFSoftShadowMap
  renderer.toneMapping = THREE.ACESFilmicToneMapping
  renderer.toneMappingExposure = 1.05
  const canvas = renderer.domElement
  canvas.tabIndex = 0
  canvas.setAttribute('aria-label', '三维建筑视图，方向键平移')
  host.value.appendChild(canvas)

  controls = new OrbitControls(camera, canvas)
  controls.enablePan = true
  controls.screenSpacePanning = true
  controls.enableDamping = !window.matchMedia('(prefers-reduced-motion: reduce)').matches
  controls.dampingFactor = 0.08
  controls.target.set(0, 1.2, 0)
  controls.listenToKeyEvents(canvas)
  applyDragMode()

  scene.add(new THREE.AmbientLight(0x8fb8d8, 1.1))
  sunLight = new THREE.DirectionalLight(0xffffff, 2.1)
  sunLight.position.set(24, 32, 18)
  sunLight.castShadow = true
  sunLight.shadow.mapSize.set(2048, 2048)
  scene.add(sunLight)
  scene.add(sunLight.target)
  fillLight = new THREE.DirectionalLight(0x2fd0ff, 0.55)
  fillLight.position.set(-18, 14, -16)
  scene.add(fillLight)

  resizeObserver = new ResizeObserver(onResize)
  resizeObserver.observe(host.value)
}

const rebuildContent = (): void => {
  if (!scene) return
  if (contentRoot) {
    scene.remove(contentRoot)
    disposeObject(contentRoot)
    contentRoot = null
  }
  demoGroups = []
  routeObject = null
  fitTarget = null

  if (props.model?.semantic) buildSemanticModel(props.model.semantic)
  else if (props.model) buildFlatModel(props.model)
  else {
    contentRoot = new THREE.Group()
    scene.add(contentRoot)
  }
  applyFloorState()
}

const onResize = (): void => {
  if (!host.value || !renderer || !camera) return
  const { clientWidth: width, clientHeight: height } = host.value
  if (!width || !height) return
  camera.aspect = width / height
  camera.updateProjectionMatrix()
  renderer.setSize(width, height)
}

const applyFloorState = (): void => {
  if (contentRoot && props.model) {
    contentRoot.visible = true
    return
  }
  demoGroups.forEach((group, index) => {
    group.visible = props.floor === 0 || props.floor === index + 1
    group.position.y = group.userData.baseY + (props.exploded ? index * 2.3 : 0)
  })
  if (routeObject) routeObject.visible = props.showRoute
  if (gridHelper) gridHelper.visible = props.showGrid
}

const animate = (): void => {
  frame = requestAnimationFrame(animate)
  controls?.update()
  if (scene && renderer && camera) renderer.render(scene, camera)
}

watch(() => props.floor, applyFloorState)
watch(() => props.exploded, applyFloorState)
watch(() => props.showRoute, applyFloorState)
watch(() => props.panMode, applyDragMode)
watch(() => props.showGrid, () => {
  if (gridHelper) gridHelper.visible = props.showGrid
})
watch(() => props.model, () => rebuildContent())

onMounted(() => {
  buildScene()
  rebuildContent()
  animate()
})

onBeforeUnmount(() => {
  cancelAnimationFrame(frame)
  resizeObserver?.disconnect()
  if (contentRoot) disposeObject(contentRoot)
  if (gridHelper && scene) {
    scene.remove(gridHelper)
    gridHelper.geometry.dispose()
    const material = gridHelper.material
    if (Array.isArray(material)) material.forEach((item) => item.dispose())
    else material.dispose()
  }
  controls?.dispose()
  renderer?.dispose()
  renderer?.domElement.remove()
})

defineExpose({ resetView })
</script>

<template>
  <div ref="host" class="three-building" :class="{ 'pan-mode': props.panMode }">
    <div class="scene-corners"><i></i><i></i><i></i><i></i></div>
    <div class="scene-status">
      <span></span>
      <div><b>{{ statusMain }}</b><small>{{ statusDetail }}</small></div>
    </div>
    <div class="floor-labels">
      <span v-for="label in floorLabel" :key="label">{{ label }}</span>
    </div>
    <div class="model-legend">
      <span v-if="props.model"><i class="wall-dot"></i>墙体</span>
      <span v-if="props.model"><i class="door-dot"></i>门扇 / 门框</span>
      <span v-if="props.model"><i class="window-dot"></i>窗户</span>
      <span v-if="hasElevators"><i class="elevator-dot"></i>电梯井（禁乘）</span>
      <span v-if="hasStairs"><i class="stair-dot"></i>疏散楼梯</span>
      <span v-if="hasExitDoors"><i class="exit-dot"></i>疏散出口门</span>
      <span v-if="!props.model"><i class="route-dot"></i>最优疏散路径</span>
      <span v-if="!props.model"><i class="exit-dot"></i>安全出口</span>
    </div>
    <div class="webgl-label"><span></span>WEBGL DIGITAL TWIN · REAL SCALE</div>
    <div class="axis"><b>Y</b><i></i><em>X</em></div>
  </div>
</template>

<style scoped>
.three-building{width:100%;height:100%;position:relative;overflow:hidden;background:#0b1825}
.three-building :deep(canvas){display:block;cursor:grab}
.three-building :deep(canvas:active){cursor:grabbing}
.three-building :deep(canvas:focus-visible){outline:2px solid #75d9f9;outline-offset:-3px}
.three-building > div{pointer-events:none}
.three-building.pan-mode :deep(canvas){cursor:move}
.scene-corners{display:none}
.scene-status{position:absolute;z-index:3;left:18px;top:16px;display:flex;align-items:center;gap:9px;padding:10px 12px;border:1px solid #36546c;border-radius:5px;background:#101f2d}
.scene-status>span{width:8px;height:8px;border-radius:50%;background:#34d399}
.scene-status div{display:flex;flex-direction:column}
.scene-status b{font:600 11px var(--font-mono);letter-spacing:.4px;color:#d2e1e9}
.scene-status small{margin-top:3px;color:#91a8b7;font:11px var(--font-mono)}
.floor-labels{position:absolute;z-index:3;right:18px;top:70px;display:flex;flex-direction:column;gap:6px;pointer-events:none}
.floor-labels span{padding:7px 10px;color:#a7bdca;border:1px solid #36546c;border-radius:4px;background:#101f2d;font:11px var(--font-mono);text-align:right}
.floor-labels span:nth-child(2){color:#ff9aac;border-color:#684051}
.model-legend{position:absolute;z-index:3;left:18px;bottom:42px;display:flex;gap:15px;color:#9bb1bf;font-size:11px}
.model-legend span{display:flex;align-items:center;gap:6px}
.model-legend i{width:14px;height:3px;background:#34d399}
.model-legend .wall-dot{background:#7fa8c4;width:7px;height:7px;border-radius:1px}
.model-legend .door-dot{background:#b07d52;width:7px;height:7px;border-radius:1px}
.model-legend .window-dot{background:#9fd8f2;width:7px;height:7px;border-radius:1px}
.model-legend .elevator-dot{background:#f59e0b;width:7px;height:7px;border-radius:1px}
.model-legend .stair-dot{background:#10b981;width:7px;height:7px;border-radius:1px}
.model-legend .exit-dot{width:7px;height:7px;border-radius:1px}
.webgl-label{position:absolute;left:18px;bottom:17px;z-index:2;color:#8ca5b5;font:11px var(--font-mono);letter-spacing:.6px}
.webgl-label span{display:inline-block;width:7px;height:7px;border-radius:50%;background:#34d399;margin-right:6px}
.axis{position:absolute;right:22px;bottom:21px;font:11px var(--font-mono);color:#7dc8e5}
.axis i{display:block;width:30px;height:1px;background:#e56b7f;transform:rotate(-20deg)}
.axis b{position:absolute;bottom:0;right:7px}
.axis em{color:#f18395;font-style:normal;position:absolute;right:-4px;top:2px}
@media (max-width: 640px) {
  .floor-labels { top: 72px; right: 12px; }
  .scene-status { left: 12px; top: 12px; max-width: calc(100% - 24px); }
  .model-legend { left: 12px; bottom: 38px; flex-wrap: wrap; gap: 10px; }
  .webgl-label { left: 12px; bottom: 14px; font-size: 10px; }
}
</style>

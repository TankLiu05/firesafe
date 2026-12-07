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
  model?: BuildingModel | null
}>(), { floor: 0, exploded: false, showRoute: false, showGrid: true, model: null })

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
let fitTarget: THREE.Object3D | null = null

const semantic = computed(() => props.model?.semantic ?? null)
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
  glass: new THREE.MeshPhysicalMaterial({
    color: 0x9fd8f2, transparent: true, opacity: 0.4, roughness: 0.14, transmission: 0.35, metalness: 0.05,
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

const fitCamera = (target: THREE.Object3D): void => {
  if (!camera || !controls || !scene) return
  const box = new THREE.Box3().setFromObject(target)
  if (box.isEmpty()) return
  const size = box.getSize(new THREE.Vector3())
  const center = box.getCenter(new THREE.Vector3())
  const maxDim = Math.max(size.x, size.y, size.z, 1)

  camera.near = Math.max(0.05, maxDim / 2000)
  camera.far = maxDim * 120
  const distance = (maxDim / 2) / Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2) * 1.45
  const direction = new THREE.Vector3(0.62, 0.72, 0.92).normalize()
  camera.position.copy(center).addScaledVector(direction, distance)
  camera.updateProjectionMatrix()

  controls.target.copy(center)
  controls.minDistance = Math.max(0.4, maxDim * 0.01)
  controls.maxDistance = maxDim * 6
  controls.maxPolarAngle = Math.PI / 2.02
  controls.update()

  scene.fog = new THREE.Fog(SCENE_BG, maxDim * 2.6, maxDim * 10)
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

// -------------------------------------------------------------- content builders

const isOuterWall = (box: SemanticBox, bounds: SemanticBuildingModel['bounds']): boolean => {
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
  model.walls.forEach((box) => (isOuterWall(box, bounds) ? outerBoxes : innerBoxes).push(box))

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

  const windowMesh = mergeBoxes(model.windows as SemanticWindow[], materials.glass, false)
  if (windowMesh) root.add(windowMesh)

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
  fitCamera(root)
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

  camera = new THREE.PerspectiveCamera(42, host.value.clientWidth / host.value.clientHeight, 0.1, 1000)
  camera.position.set(22, 22, 30)

  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true })
  renderer.setSize(host.value.clientWidth, host.value.clientHeight)
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = THREE.PCFSoftShadowMap
  renderer.toneMapping = THREE.ACESFilmicToneMapping
  renderer.toneMappingExposure = 1.05
  host.value.appendChild(renderer.domElement)

  controls = new OrbitControls(camera, renderer.domElement)
  controls.enableDamping = true
  controls.dampingFactor = 0.08
  controls.target.set(0, 1.2, 0)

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

  window.addEventListener('resize', onResize)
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

  if (props.model?.semantic) buildSemanticModel(props.model.semantic)
  else if (props.model) buildFlatModel(props.model)
  else buildDemoScene()
  applyFloorState()
}

const onResize = (): void => {
  if (!host.value || !renderer || !camera) return
  camera.aspect = host.value.clientWidth / host.value.clientHeight
  camera.updateProjectionMatrix()
  renderer.setSize(host.value.clientWidth, host.value.clientHeight)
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
  window.removeEventListener('resize', onResize)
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
  <div ref="host" class="three-building">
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
      <span v-if="props.model"><i class="door-dot"></i>门窗</span>
      <span v-if="!props.model"><i class="route-dot"></i>最优疏散路径</span>
      <span v-if="!props.model"><i class="exit-dot"></i>安全出口</span>
    </div>
    <div class="webgl-label"><span></span>WEBGL DIGITAL TWIN · REAL SCALE</div>
    <div class="axis"><b>Y</b><i></i><em>X</em></div>
  </div>
</template>

<style scoped>
.three-building{width:100%;height:100%;position:relative;overflow:hidden;background:#0b1825}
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
.model-legend .exit-dot{width:7px;height:7px;border-radius:1px}
.webgl-label{position:absolute;left:18px;bottom:17px;z-index:2;color:#8ca5b5;font:11px var(--font-mono);letter-spacing:.6px}
.webgl-label span{display:inline-block;width:7px;height:7px;border-radius:50%;background:#34d399;margin-right:6px}
.axis{position:absolute;right:22px;bottom:21px;font:11px var(--font-mono);color:#7dc8e5}
.axis i{display:block;width:30px;height:1px;background:#e56b7f;transform:rotate(-20deg)}
.axis b{position:absolute;bottom:0;right:7px}
.axis em{color:#f18395;font-style:normal;position:absolute;right:-4px;top:2px}
</style>

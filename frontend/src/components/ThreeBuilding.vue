<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import type { BuildingModel, DrawingSegment, SemanticBox } from '../types/building-model'

const props = withDefaults(defineProps<{ floor?: number; exploded?: boolean; showRoute?: boolean; model?: BuildingModel | null }>(), { floor: 0, exploded: false, showRoute: false, model: null })
const host = ref<HTMLDivElement>()
let renderer: THREE.WebGLRenderer | undefined
let scene: THREE.Scene | undefined
let camera: THREE.PerspectiveCamera | undefined
let controls: OrbitControls | undefined
let frame = 0
const floorGroups: THREE.Group[] = []

const createWall = (w: number, h: number, d: number, x: number, y: number, z: number, material: THREE.Material) => {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), material)
  mesh.position.set(x, y, z); return mesh
}

const segmentLength = (line: DrawingSegment) => Math.hypot(line.end.x - line.start.x, line.end.y - line.start.y)
const annotationLayerPattern = /dim|dims|text|border|center|hatch|hidden|phantom|defpoint|axis|标注|文字|图框|中心线|轴线/i

const getSegmentStyle = (line: DrawingSegment, worldLength: number) => {
  const curved = line.entityType === 'ARC' || line.entityType === 'CIRCLE'
  const ignoredLayer = annotationLayerPattern.test(line.layer)
  const explicitlyStructural = line.kind === 'wall' || line.kind === 'door' || line.kind === 'window'
  const structuralCandidate = explicitlyStructural || (line.kind === 'vector' && !curved && !ignoredLayer && worldLength >= 1.05)

  if (line.kind === 'device' || line.kind === 'exit') return { height: .58, thickness: .1, visible: true }
  if (line.kind === 'door' || line.kind === 'window') return { height: 2.05, thickness: .09, visible: true }
  if (structuralCandidate) return { height: 2.85, thickness: .1, visible: true }
  return { height: .12, thickness: .045, visible: !ignoredLayer }
}

const buildSemanticModel = () => {
  if (!scene || !props.model?.semantic) return false
  const semantic = props.model.semantic
  const bounds = semantic.bounds
  const sourceWidth = Math.max(.1, bounds.maxX - bounds.minX)
  const sourceDepth = Math.max(.1, bounds.maxZ - bounds.minZ)
  const horizontalScale = 24 / Math.max(sourceWidth, sourceDepth)
  const centerX = (bounds.minX + bounds.maxX) / 2
  const centerZ = (bounds.minZ + bounds.maxZ) / 2

  const base = createWall(
    sourceWidth * horizontalScale + .8,
    .22,
    sourceDepth * horizontalScale + .8,
    0,
    0,
    0,
    new THREE.MeshStandardMaterial({ color: 0x0d2948, metalness: .28, roughness: .72 }),
  )
  base.receiveShadow = true
  scene.add(base)

  const group = new THREE.Group()
  group.userData.baseY = 0
  const wallMaterial = new THREE.MeshStandardMaterial({ color: 0x5f91ad, roughness: .72, metalness: .08 })
  const wallEdgeMaterial = new THREE.LineBasicMaterial({ color: 0xa8d8ec, transparent: true, opacity: .36 })
  const doorMaterial = new THREE.MeshStandardMaterial({ color: 0x9b7351, roughness: .68 })
  const windowMaterial = new THREE.MeshPhysicalMaterial({ color: 0x88c9e8, transparent: true, opacity: .42, roughness: .18, transmission: .25 })
  const furnitureMaterial = new THREE.MeshStandardMaterial({ color: 0x718796, roughness: .78, metalness: .04 })

  const addBox = (box: SemanticBox, material: THREE.Material, withEdges = false) => {
    const width = Math.max(.04, box.dimensions.width * horizontalScale)
    const depth = Math.max(.04, box.dimensions.depth * horizontalScale)
    const height = box.dimensions.height
    const mesh = createWall(
      width,
      height,
      depth,
      (box.position.x - centerX) * horizontalScale,
      box.position.y,
      (box.position.z - centerZ) * horizontalScale,
      material,
    )
    mesh.rotation.y = box.rotationY
    mesh.castShadow = true
    mesh.receiveShadow = true
    group.add(mesh)
    if (withEdges) {
      const edges = new THREE.LineSegments(new THREE.EdgesGeometry(mesh.geometry), wallEdgeMaterial)
      edges.position.copy(mesh.position)
      edges.rotation.copy(mesh.rotation)
      group.add(edges)
    }
  }

  semantic.walls.forEach((box) => addBox(box, wallMaterial, true))
  semantic.doors.forEach((box) => addBox(box, doorMaterial))
  semantic.windows.forEach((box) => addBox(box, windowMaterial))
  const furniture = semantic.furniture ?? []
  if (furniture.length) {
    const furnitureGeometry = new THREE.BoxGeometry(1, 1, 1)
    const furnitureMesh = new THREE.InstancedMesh(furnitureGeometry, furnitureMaterial, furniture.length)
    const transform = new THREE.Object3D()
    furniture.forEach((box, index) => {
      transform.position.set(
        (box.position.x - centerX) * horizontalScale,
        box.position.y,
        (box.position.z - centerZ) * horizontalScale,
      )
      transform.rotation.set(0, box.rotationY, 0)
      transform.scale.set(
        Math.max(.025, box.dimensions.width * horizontalScale),
        box.dimensions.height,
        Math.max(.025, box.dimensions.depth * horizontalScale),
      )
      transform.updateMatrix()
      furnitureMesh.setMatrixAt(index, transform.matrix)
    })
    furnitureMesh.instanceMatrix.needsUpdate = true
    furnitureMesh.castShadow = true
    furnitureMesh.receiveShadow = true
    group.add(furnitureMesh)
  }
  floorGroups.push(group)
  scene.add(group)
  return true
}

const buildImportedModel = () => {
  if (!scene || !props.model) return
  if (buildSemanticModel()) return
  const model = props.model
  const sourceMax = Math.max(model.canvas.width, model.canvas.height, 1)
  const scale = 24 / sourceMax
  const width = Math.max(4, model.canvas.width * scale)
  const depth = Math.max(4, model.canvas.height * scale)
  const base = createWall(width + .6, .28, depth + .6, 0, 0, 0, new THREE.MeshStandardMaterial({ color: 0x0d2948, metalness: .35, roughness: .62 }))
  base.receiveShadow = true; scene.add(base)

  const group = new THREE.Group(); group.userData.baseY = 0
  const materialByKind: Record<DrawingSegment['kind'], THREE.MeshStandardMaterial> = {
    wall: new THREE.MeshStandardMaterial({ color: 0x43c8ef, emissive: 0x082f45, transparent: true, opacity: .78, roughness: .38 }),
    vector: new THREE.MeshStandardMaterial({ color: 0x6ccfee, emissive: 0x082a3c, transparent: true, opacity: .58, roughness: .45 }),
    door: new THREE.MeshStandardMaterial({ color: 0xf59e0b, emissive: 0x3d2500, transparent: true, opacity: .85 }),
    window: new THREE.MeshStandardMaterial({ color: 0x60a5fa, emissive: 0x102b52, transparent: true, opacity: .52 }),
    exit: new THREE.MeshStandardMaterial({ color: 0x22d3a6, emissive: 0x064b3b }),
    device: new THREE.MeshStandardMaterial({ color: 0xef5368, emissive: 0x4b0b16 }),
  }

  model.segments
    .filter((line) => {
      const worldLength = segmentLength(line) * scale
      return worldLength > .08 && getSegmentStyle(line, worldLength).visible
    })
    .sort((a, b) => segmentLength(b) - segmentLength(a))
    .forEach((line) => {
      const dx = (line.end.x - line.start.x) * scale
      const dz = (line.end.y - line.start.y) * scale
      const length = Math.hypot(dx, dz)
      const { height, thickness } = getSegmentStyle(line, length)
      const x = ((line.start.x + line.end.x) / 2 - model.canvas.width / 2) * scale
      const z = ((line.start.y + line.end.y) / 2 - model.canvas.height / 2) * scale
      const mesh = createWall(length, height, thickness, x, height / 2, z, materialByKind[line.kind])
      mesh.rotation.y = -Math.atan2(dz, dx)
      group.add(mesh)
    })
  floorGroups.push(group); scene.add(group)
}

const buildScene = () => {
  if (!host.value) return
  scene = new THREE.Scene()
  scene.background = new THREE.Color(0x06152b)
  scene.fog = new THREE.FogExp2(0x06152b, 0.025)
  camera = new THREE.PerspectiveCamera(42, host.value.clientWidth / host.value.clientHeight, .1, 1000)
  camera.position.set(22, 22, 30)
  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true })
  renderer.setSize(host.value.clientWidth, host.value.clientHeight)
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
  renderer.shadowMap.enabled = true
  host.value.appendChild(renderer.domElement)
  controls = new OrbitControls(camera, renderer.domElement)
  controls.enableDamping = true; controls.target.set(0, props.model ? 1.2 : 4, 0); controls.maxPolarAngle = Math.PI / 2.05

  scene.add(new THREE.AmbientLight(0x86bfff, 1.5))
  const sun = new THREE.DirectionalLight(0xffffff, 2.2); sun.position.set(12, 22, 10); sun.castShadow = true; scene.add(sun)
  const cyan = new THREE.PointLight(0x20ccff, 45, 35); cyan.position.set(-10, 8, -10); scene.add(cyan)

  const grid = new THREE.GridHelper(60, 60, 0x1b9cc4, 0x103454); grid.position.y = -.05; scene.add(grid)
  if (props.model) {
    buildImportedModel()
    applyFloorState()
    animate()
    return
  }
  const base = createWall(24, .35, 15, 0, 0, 0, new THREE.MeshStandardMaterial({ color: 0x0d2948, metalness: .45, roughness: .5 })); base.receiveShadow = true; scene.add(base)

  for (let f = 0; f < 3; f++) {
    const group = new THREE.Group(); group.userData.baseY = f * 4.1; group.position.y = f * 4.1
    const glass = new THREE.MeshPhysicalMaterial({ color: f === 1 ? 0x155a78 : 0x164261, transparent: true, opacity: .4, roughness: .2, metalness: .2, side: THREE.DoubleSide })
    const wall = new THREE.MeshStandardMaterial({ color: 0x3cc4ef, emissive: 0x092f46, transparent: true, opacity: .75, roughness: .32 })
    const floor = createWall(23.6, .18, 14.6, 0, .12, 0, new THREE.MeshStandardMaterial({ color: 0x0e3151, metalness: .35, roughness: .65 })); group.add(floor)
    group.add(createWall(24, 3.5, .18, 0, 1.85, -7.5, glass), createWall(24, 3.5, .18, 0, 1.85, 7.5, glass), createWall(.18, 3.5, 15, -12, 1.85, 0, glass), createWall(.18, 3.5, 15, 12, 1.85, 0, glass))
    group.add(createWall(.15, 3.2, 15, -4.2, 1.7, 0, wall), createWall(.15, 3.2, 15, 4.2, 1.7, 0, wall), createWall(24, 3.2, .12, 0, 1.7, 0, wall))
    for (let x = -10; x <= 10; x += 2) {
      const frameH = createWall(.06, 3.1, .12, x, 1.75, 7.62, new THREE.MeshBasicMaterial({ color: 0x64dbff })); group.add(frameH)
    }
    const edge = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(24, 3.5, 15)), new THREE.LineBasicMaterial({ color: 0x40cdf5, transparent: true, opacity: .55 })); edge.position.y = 1.85; group.add(edge)
    floorGroups.push(group); scene.add(group)
  }
  const roof = createWall(24.5, .3, 15.5, 0, 12.5, 0, new THREE.MeshStandardMaterial({ color: 0x153856, metalness: .65, roughness: .35 })); scene.add(roof)

  const exitMat = new THREE.MeshBasicMaterial({ color: 0x22f4b5 })
  ;[-8, 8].forEach(x => { const sign = createWall(2.1, .8, .08, x, 1.7, 7.68, exitMat); scene!.add(sign) })

  const routeMat = new THREE.LineBasicMaterial({ color: 0x33ffb5 })
  const pts = [new THREE.Vector3(0, 4.5, -2), new THREE.Vector3(-5, 4.5, 0), new THREE.Vector3(-8, 4.5, 3), new THREE.Vector3(-8, .4, 7.8)]
  const route = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), routeMat); route.name = 'route'; route.visible = props.showRoute; scene.add(route)

  applyFloorState()
  animate()
}

const applyFloorState = () => {
  floorGroups.forEach((group, index) => {
    group.visible = props.floor === 0 || props.floor === index + 1
    group.position.y = group.userData.baseY + (props.exploded ? index * 2.3 : 0)
  })
  const route = scene?.getObjectByName('route'); if (route) route.visible = props.showRoute
}
watch(() => [props.floor, props.exploded, props.showRoute], applyFloorState)

const animate = () => {
  frame = requestAnimationFrame(animate); controls?.update()
  if (scene && renderer && camera) renderer.render(scene, camera)
}
const resize = () => {
  if (!host.value || !renderer || !camera) return
  camera.aspect = host.value.clientWidth / host.value.clientHeight; camera.updateProjectionMatrix(); renderer.setSize(host.value.clientWidth, host.value.clientHeight)
}
onMounted(() => { buildScene(); window.addEventListener('resize', resize) })
onBeforeUnmount(() => { cancelAnimationFrame(frame); window.removeEventListener('resize', resize); controls?.dispose(); renderer?.dispose(); renderer?.domElement.remove(); scene?.traverse(o => { if (o instanceof THREE.Mesh) { o.geometry.dispose(); const m = o.material; const disposeMaterial = (material: THREE.Material) => { if ('map' in material && material.map instanceof THREE.Texture) material.map.dispose(); material.dispose() }; if (Array.isArray(m)) m.forEach(disposeMaterial); else disposeMaterial(m) } }) })
</script>
<template>
  <div ref="host" class="three-building">
    <div class="scene-corners"><i></i><i></i><i></i><i></i></div>
    <div class="scene-status"><span></span><div><b>DIGITAL TWIN ONLINE</b><small>{{ model?.semantic ? `FLOORVIZ / ${model.semantic.metadata.wallCenterlines} WALLS` : model ? `${model.source.fileType.toUpperCase()} / ${model.stats.segments} SEGMENTS` : 'FS-EDU / 2,860 m²' }}</small></div></div>
    <div v-if="!model" class="floor-labels"><span>F3 · 教学空间</span><span>F2 · 火灾推演层</span><span>F1 · 首层疏散区</span></div>
    <div v-else class="floor-labels"><span>F1 · 上传图纸生成层</span></div>
    <div class="model-legend"><span><i class="route-dot"></i>最优疏散路径</span><span><i class="exit-dot"></i>安全出口</span></div>
    <div class="webgl-label"><span></span>WEBGL DIGITAL TWIN</div>
    <div class="axis"><b>Y</b><i></i><em>X</em></div>
  </div>
</template>
<style scoped>
.three-building{width:100%;height:100%;position:relative;overflow:hidden;background:#0b1825}.scene-corners{display:none}
.scene-status{position:absolute;z-index:3;left:18px;top:16px;display:flex;align-items:center;gap:9px;padding:10px 12px;border:1px solid #36546c;border-radius:5px;background:#101f2d}.scene-status>span{width:8px;height:8px;border-radius:50%;background:#34d399}.scene-status div{display:flex;flex-direction:column}.scene-status b{font:600 11px var(--font-mono);letter-spacing:.4px;color:#d2e1e9}.scene-status small{margin-top:3px;color:#91a8b7;font:11px var(--font-mono)}
.floor-labels{position:absolute;z-index:3;right:18px;top:70px;display:flex;flex-direction:column;gap:6px;pointer-events:none}.floor-labels span{padding:7px 10px;color:#a7bdca;border:1px solid #36546c;border-radius:4px;background:#101f2d;font:11px var(--font-mono);text-align:right}.floor-labels span:nth-child(2){color:#ff9aac;border-color:#684051}
.model-legend{position:absolute;z-index:3;left:18px;bottom:42px;display:flex;gap:15px;color:#9bb1bf;font-size:11px}.model-legend span{display:flex;align-items:center;gap:6px}.model-legend i{width:14px;height:3px;background:#34d399}.model-legend .exit-dot{width:7px;height:7px;border-radius:1px}
.webgl-label{position:absolute;left:18px;bottom:17px;z-index:2;color:#8ca5b5;font:11px var(--font-mono);letter-spacing:.6px}.webgl-label span{display:inline-block;width:7px;height:7px;border-radius:50%;background:#34d399;margin-right:6px}.axis{position:absolute;right:22px;bottom:21px;font:11px var(--font-mono);color:#7dc8e5}.axis i{display:block;width:30px;height:1px;background:#e56b7f;transform:rotate(-20deg)}.axis b{position:absolute;bottom:0;right:7px}.axis em{color:#f18395;font-style:normal;position:absolute;right:-4px;top:2px}
</style>

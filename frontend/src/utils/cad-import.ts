import { OPS, getDocument, GlobalWorkerOptions } from 'pdfjs-dist'
import pdfWorkerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { parseDxf, type DxfData, type DxfEntity, type DxfVertex } from 'dxf-render'
import type { BuildingModel, DrawingSegment, DrawingSource, Point2D } from '../types/building-model'

GlobalWorkerOptions.workerSrc = pdfWorkerUrl

type Matrix = [number, number, number, number, number, number]
type RawSegment = { start: Point2D; end: Point2D; layer: string; entityType: string }

const identity: Matrix = [1, 0, 0, 1, 0, 0]

const multiply = (a: Matrix, b: Matrix): Matrix => [
  a[0] * b[0] + a[2] * b[1],
  a[1] * b[0] + a[3] * b[1],
  a[0] * b[2] + a[2] * b[3],
  a[1] * b[2] + a[3] * b[3],
  a[0] * b[4] + a[2] * b[5] + a[4],
  a[1] * b[4] + a[3] * b[5] + a[5],
]

const transformPoint = (matrix: Matrix, point: Point2D): Point2D => ({
  x: matrix[0] * point.x + matrix[2] * point.y + matrix[4],
  y: matrix[1] * point.x + matrix[3] * point.y + matrix[5],
})

const classifyLayer = (layer = ''): DrawingSegment['kind'] => {
  const value = layer.toLowerCase()
  if (/wall|墙|a-wall/.test(value)) return 'wall'
  if (/door|门|a-door/.test(value)) return 'door'
  if (/window|窗|a-window/.test(value)) return 'window'
  if (/exit|出口|疏散/.test(value)) return 'exit'
  if (/hydrant|extinguisher|sprinkler|smoke|消防|消火栓|灭火器|喷淋|烟感/.test(value)) return 'device'
  return 'vector'
}

const distance = (a: Point2D, b: Point2D) => Math.hypot(b.x - a.x, b.y - a.y)

function normalizeModel(raw: RawSegment[], fileName: string, fileType: DrawingSource, labels: BuildingModel['labels'] = []): BuildingModel {
  const usable = raw.filter((line) => Number.isFinite(line.start.x) && Number.isFinite(line.start.y) && Number.isFinite(line.end.x) && Number.isFinite(line.end.y) && distance(line.start, line.end) > 0.01)
  if (usable.length < 4) {
    throw new Error(fileType === 'pdf' ? '没有检测到足够的矢量线条。请使用矢量 PDF，扫描版 PDF 请先转换为 DXF。' : 'DXF 中没有检测到可用的线段或多段线。')
  }

  const xs = usable.flatMap((line) => [line.start.x, line.end.x])
  const ys = usable.flatMap((line) => [line.start.y, line.end.y])
  const minX = Math.min(...xs); const maxX = Math.max(...xs)
  const minY = Math.min(...ys); const maxY = Math.max(...ys)
  const width = Math.max(1, maxX - minX); const height = Math.max(1, maxY - minY)
  const scale = 1000 / Math.max(width, height)
  const seen = new Set<string>()
  const segments: DrawingSegment[] = []

  usable.forEach((line) => {
    const start = { x: Number(((line.start.x - minX) * scale).toFixed(3)), y: Number(((maxY - line.start.y) * scale).toFixed(3)) }
    const end = { x: Number(((line.end.x - minX) * scale).toFixed(3)), y: Number(((maxY - line.end.y) * scale).toFixed(3)) }
    if (distance(start, end) < 0.35) return
    const forward = `${start.x},${start.y}:${end.x},${end.y}`
    const backward = `${end.x},${end.y}:${start.x},${start.y}`
    const key = forward < backward ? forward : backward
    if (seen.has(key)) return
    seen.add(key)
    segments.push({ id: `S${String(segments.length + 1).padStart(4, '0')}`, start, end, layer: line.layer || '0', entityType: line.entityType, kind: classifyLayer(line.layer) })
  })

  const normalizedLabels = labels.map((label) => ({ ...label, x: Number(((label.x - minX) * scale).toFixed(3)), y: Number(((maxY - label.y) * scale).toFixed(3)) }))
  const layerCount = new Set(segments.map((line) => line.layer)).size
  const count = (kind: DrawingSegment['kind']) => segments.filter((line) => line.kind === kind).length

  return {
    schema: 'firesafe-building-model@2',
    source: { fileName, fileType, generatedAt: new Date().toISOString(), ...(fileType === 'pdf' ? { page: 1 } : {}) },
    canvas: {
      width: Number((width * scale).toFixed(3)),
      height: Number((height * scale).toFixed(3)),
      units: 'drawing-unit',
      rawBounds: { minX, maxX, minY, maxY, scale },
    },
    segments,
    labels: normalizedLabels,
    stats: { segments: segments.length, walls: count('wall'), doors: count('door'), windows: count('window'), exits: count('exit'), devices: count('device'), layers: layerCount, labels: normalizedLabels.length },
  }
}

type PolyVertex = DxfVertex & { bulge?: number }

const tessellateBulge = (p1: PolyVertex, p2: PolyVertex, bulge: number): Point2D[] => {
  const dx = p2.x - p1.x
  const dy = p2.y - p1.y
  const chord = Math.hypot(dx, dy)
  if (Math.abs(bulge) < 1e-6 || chord < 1e-9) return [p1, p2]
  const sweep = 4 * Math.atan(bulge)
  const distanceToCenter = (chord / 2) * ((1 - bulge * bulge) / (2 * bulge))
  const nx = -dy / chord
  const ny = dx / chord
  const cx = (p1.x + p2.x) / 2 + nx * distanceToCenter
  const cy = (p1.y + p2.y) / 2 + ny * distanceToCenter
  const radius = Math.hypot(p1.x - cx, p1.y - cy)
  const startAngle = Math.atan2(p1.y - cy, p1.x - cx)
  const steps = Math.max(4, Math.ceil(Math.abs(sweep) / (Math.PI / 18)))
  const points: Point2D[] = []
  for (let step = 0; step <= steps; step += 1) {
    const angle = startAngle + sweep * (step / steps)
    points.push({ x: cx + Math.cos(angle) * radius, y: cy + Math.sin(angle) * radius })
  }
  return points
}

const addPolyline = (raw: RawSegment[], vertices: PolyVertex[], layer: string, entityType: string, closed = false, matrix: Matrix = identity) => {
  if (vertices.length < 2) return
  const count = closed ? vertices.length : vertices.length - 1
  for (let i = 0; i < count; i += 1) {
    const a = vertices[i]
    const b = vertices[(i + 1) % vertices.length]
    const bulge = a.bulge ?? 0
    const spanPoints = Math.abs(bulge) > 1e-6 ? tessellateBulge(a, b, bulge) : [a, b]
    for (let j = 1; j < spanPoints.length; j += 1) {
      raw.push({
        start: transformPoint(matrix, spanPoints[j - 1]),
        end: transformPoint(matrix, spanPoints[j]),
        layer,
        entityType,
      })
    }
  }
}

function extractDxfEntity(
  raw: RawSegment[],
  labels: BuildingModel['labels'],
  entity: DxfEntity,
  dxfData: DxfData,
  matrix: Matrix = identity,
  inheritedLayer = '0',
  depth = 0,
) {
  const item = entity as DxfEntity & {
    type: string
    vertices?: DxfVertex[]
    shape?: boolean
    center?: DxfVertex
    radius?: number
    startAngle?: number
    endAngle?: number
    name?: string
    position?: DxfVertex
    rotation?: number
    xScale?: number
    yScale?: number
    columnCount?: number
    rowCount?: number
    columnSpacing?: number
    rowSpacing?: number
    attribs?: DxfEntity[]
    text?: string
    startPoint?: DxfVertex
    controlPoints?: DxfVertex[]
    fitPoints?: DxfVertex[]
  }
  const layer = !item.layer || item.layer === '0' ? inheritedLayer : item.layer
  if (item.type === 'INSERT' && item.name && item.position && depth < 10) {
    const block = dxfData.blocks?.[item.name]
    if (!block?.entities?.length) return
    const angle = (item.rotation ?? 0) * Math.PI / 180
    const cos = Math.cos(angle); const sin = Math.sin(angle)
    const columns = Math.max(1, item.columnCount ?? 1); const rows = Math.max(1, item.rowCount ?? 1)
    for (let row = 0; row < rows; row += 1) {
      for (let column = 0; column < columns; column += 1) {
        const x = item.position.x + column * (item.columnSpacing ?? 0)
        const y = item.position.y + row * (item.rowSpacing ?? 0)
        const local: Matrix = [cos * (item.xScale ?? 1), sin * (item.xScale ?? 1), -sin * (item.yScale ?? 1), cos * (item.yScale ?? 1), x, y]
        const world = multiply(matrix, local)
        block.entities.forEach((child) => extractDxfEntity(raw, labels, child, dxfData, world, layer, depth + 1))
        if (row === 0 && column === 0) item.attribs?.forEach((child) => extractDxfEntity(raw, labels, child, dxfData, world, layer, depth + 1))
      }
    }
    return
  }
  if (item.type === 'LINE' && item.vertices) addPolyline(raw, item.vertices, layer, item.type, false, matrix)
  if ((item.type === 'POLYLINE' || item.type === 'LWPOLYLINE') && item.vertices) addPolyline(raw, item.vertices, layer, item.type, item.shape, matrix)
  if (item.type === 'MLINE' && item.vertices) addPolyline(raw, item.vertices, layer, item.type, false, matrix)
  if ((item.type === 'SPLINE' || item.type === 'HELIX') && (item.fitPoints?.length || item.controlPoints?.length)) addPolyline(raw, item.fitPoints?.length ? item.fitPoints : item.controlPoints!, layer, item.type, false, matrix)
  if ((item.type === 'CIRCLE' || item.type === 'ARC') && item.center && typeof item.radius === 'number') {
    const start = item.type === 'ARC' && typeof item.startAngle === 'number' ? item.startAngle : 0
    const end = item.type === 'ARC' && typeof item.endAngle === 'number' ? item.endAngle : Math.PI * 2
    const sweep = end >= start ? end - start : end + Math.PI * 2 - start
    const steps = Math.max(12, Math.ceil(sweep / (Math.PI / 18)))
    const points = Array.from({ length: steps + 1 }, (_, index) => {
      const angle = start + sweep * (index / steps)
      return { x: item.center!.x + Math.cos(angle) * item.radius!, y: item.center!.y + Math.sin(angle) * item.radius! }
    })
    addPolyline(raw, points, layer, item.type, false, matrix)
  }
  if ((item.type === 'TEXT' || item.type === 'MTEXT' || item.type === 'ATTRIB' || item.type === 'ATTDEF') && (item.startPoint ?? item.position)) {
    const point = transformPoint(matrix, (item.startPoint ?? item.position)!)
    labels.push({ text: item.text || '', x: point.x, y: point.y, layer: layer || 'TEXT' })
  }
}

export async function importDxf(file: File, previewDxf?: string): Promise<{ model: BuildingModel; dxfData: DxfData }> {
  const text = previewDxf ?? await file.text()
  const dxfData = parseDxf(text)
  const raw: RawSegment[] = []
  const labels: BuildingModel['labels'] = []
  dxfData.entities.forEach((entity) => extractDxfEntity(raw, labels, entity, dxfData))
  return { model: normalizeModel(raw, file.name, 'dxf', labels), dxfData }
}

function curvePoint(t: number, p0: Point2D, p1: Point2D, p2: Point2D, p3?: Point2D): Point2D {
  const u = 1 - t
  if (!p3) return { x: u * u * p0.x + 2 * u * t * p1.x + t * t * p2.x, y: u * u * p0.y + 2 * u * t * p1.y + t * t * p2.y }
  return { x: u ** 3 * p0.x + 3 * u * u * t * p1.x + 3 * u * t * t * p2.x + t ** 3 * p3.x, y: u ** 3 * p0.y + 3 * u * u * t * p1.y + 3 * u * t * t * p2.y + t ** 3 * p3.y }
}

export async function importPdf(file: File): Promise<BuildingModel> {
  const loadingTask = getDocument({ data: await file.arrayBuffer() })
  const document = await loadingTask.promise
  const page = await document.getPage(1)
  const operatorList = await page.getOperatorList()
  const raw: RawSegment[] = []
  let matrix: Matrix = [...identity]
  const stack: Matrix[] = []

  operatorList.fnArray.forEach((fn, index) => {
    const args = operatorList.argsArray[index] as unknown[]
    if (fn === OPS.save) { stack.push([...matrix]); return }
    if (fn === OPS.restore) { matrix = stack.pop() ?? [...identity]; return }
    if (fn === OPS.transform) { matrix = multiply(matrix, args.slice(0, 6).map(Number) as Matrix); return }
    if (fn !== OPS.constructPath) return
    const data = (args[1] as ArrayLike<ArrayLike<number> | null> | undefined)?.[0]
    if (!data) return

    let cursor: Point2D = { x: 0, y: 0 }; let start: Point2D = cursor
    for (let i = 0; i < data.length;) {
      const command = Number(data[i++])
      if (command === 0) { cursor = { x: Number(data[i++]), y: Number(data[i++]) }; start = cursor; continue }
      if (command === 1) {
        const next = { x: Number(data[i++]), y: Number(data[i++]) }
        raw.push({ start: transformPoint(matrix, cursor), end: transformPoint(matrix, next), layer: 'PDF_VECTOR', entityType: 'PDF_PATH' }); cursor = next; continue
      }
      if (command === 2) {
        const p1 = { x: Number(data[i++]), y: Number(data[i++]) }; const p2 = { x: Number(data[i++]), y: Number(data[i++]) }; const p3 = { x: Number(data[i++]), y: Number(data[i++]) }
        let previous = cursor
        for (let step = 1; step <= 8; step += 1) { const next = curvePoint(step / 8, cursor, p1, p2, p3); raw.push({ start: transformPoint(matrix, previous), end: transformPoint(matrix, next), layer: 'PDF_VECTOR', entityType: 'PDF_PATH' }); previous = next }
        cursor = p3; continue
      }
      if (command === 3) {
        const p1 = { x: Number(data[i++]), y: Number(data[i++]) }; const p2 = { x: Number(data[i++]), y: Number(data[i++]) }
        let previous = cursor
        for (let step = 1; step <= 8; step += 1) { const next = curvePoint(step / 8, cursor, p1, p2); raw.push({ start: transformPoint(matrix, previous), end: transformPoint(matrix, next), layer: 'PDF_VECTOR', entityType: 'PDF_PATH' }); previous = next }
        cursor = p2; continue
      }
      if (command === 4) { raw.push({ start: transformPoint(matrix, cursor), end: transformPoint(matrix, start), layer: 'PDF_VECTOR', entityType: 'PDF_PATH' }); cursor = start; continue }
      break
    }
  })
  await loadingTask.destroy()
  return normalizeModel(raw, file.name, 'pdf')
}


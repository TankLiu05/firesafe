import type { BuildingModel } from '../types/building-model'

export function createBuildingModule(model: BuildingModel) {
  const payload = model.semantic
    ? {
        schema: model.schema,
        source: model.source,
        canvas: model.canvas,
        labels: model.labels,
        stats: model.stats,
        semantic: model.semantic,
      }
    : model

  return `/**\n * FireSafe 建筑图纸模型\n * 由图纸解析生成，可直接被 Three.js 与平面模块引用。\n */\nexport const buildingModel = ${JSON.stringify(payload)};\n\nexport default buildingModel;\n`
}

export function downloadBuildingModule(model: BuildingModel) {
  const blob = new Blob([createBuildingModule(model)], { type: 'text/javascript;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `${model.source.fileName.replace(/\.[^.]+$/, '').replace(/[^\w\u4e00-\u9fa5-]+/g, '-') || 'building'}-model.js`
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 500)
}

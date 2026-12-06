import type { BuildingModel } from '../types/building-model'

export function createBuildingModule(model: BuildingModel) {
  return `/**\n * FireSafe 建筑图纸模型\n * 由浏览器端解析生成，可直接被 Three.js 数据加载器引用。\n */\nexport const buildingModel = ${JSON.stringify(model, null, 2)};\n\nexport default buildingModel;\n`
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

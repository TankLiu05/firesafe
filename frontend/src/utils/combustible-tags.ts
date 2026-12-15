import type { CombustibleTag, PlanCombustibleZone } from '../types/building-model'

export interface CombustibleTagPreset {
  tag: CombustibleTag
  label: string
  shortLabel: string
  description: string
  color: string
  fillAlpha: string
  isObstacle: boolean
  fireBoost: number
  smokeBoost: number
}

export const COMBUSTIBLE_TAG_PRESETS: CombustibleTagPreset[] = [
  {
    tag: 'sofa_bed',
    label: '软体沙发 / 床铺',
    shortLabel: '沙发床铺',
    description: '高热释放 + 浓重毒烟，阻碍通行',
    color: '#ea580c',
    fillAlpha: 'rgba(234, 88, 12, 0.22)',
    isObstacle: true,
    fireBoost: 1.75,
    smokeBoost: 1.85,
  },
  {
    tag: 'wood_cabinet',
    label: '木质柜体 / 餐桌',
    shortLabel: '木质柜桌',
    description: '持续蔓延引燃，占据通道净宽',
    color: '#b45309',
    fillAlpha: 'rgba(180, 83, 9, 0.22)',
    isObstacle: true,
    fireBoost: 1.5,
    smokeBoost: 1.45,
  },
  {
    tag: 'elec_rack',
    label: '弱电柜 / 电器区',
    shortLabel: '电器弱电',
    description: '快速引发电气烟气与局部复燃',
    color: '#9333ea',
    fillAlpha: 'rgba(147, 51, 234, 0.20)',
    isObstacle: true,
    fireBoost: 1.65,
    smokeBoost: 1.7,
  },
  {
    tag: 'storage_pile',
    label: '纸箱杂物堆',
    shortLabel: '杂物堆积',
    description: '高荷载易燃点，显著放大烟毒浓度',
    color: '#dc2626',
    fillAlpha: 'rgba(220, 38, 38, 0.22)',
    isObstacle: true,
    fireBoost: 1.8,
    smokeBoost: 1.95,
  },
  {
    tag: 'kitchen_hazard',
    label: '厨房燃气 / 灶台',
    shortLabel: '厨房灶台',
    description: '明火极快窜升，易封锁相邻门洞',
    color: '#e11d48',
    fillAlpha: 'rgba(225, 29, 72, 0.24)',
    isObstacle: true,
    fireBoost: 1.9,
    smokeBoost: 1.65,
  },
  {
    tag: 'non_combustible',
    label: '不燃洁具 / 金属台',
    shortLabel: '不燃障碍',
    description: '不助燃（略抑火），仅作物理障碍阻挡行走',
    color: '#475569',
    fillAlpha: 'rgba(71, 85, 105, 0.20)',
    isObstacle: true,
    fireBoost: 0.75,
    smokeBoost: 0.8,
  },
]

export function getCombustiblePreset(tag: string | undefined): CombustibleTagPreset {
  return COMBUSTIBLE_TAG_PRESETS.find((item) => item.tag === tag) ?? COMBUSTIBLE_TAG_PRESETS[0]!
}

export function createCombustibleZone(
  tag: CombustibleTag,
  x: number,
  z: number,
  width: number,
  depth: number,
  existing: PlanCombustibleZone[],
  options?: { roomId?: number | null; source?: 'manual_box' | 'sim_quick' },
): PlanCombustibleZone {
  const preset = getCombustiblePreset(tag)
  let seq = existing.length + 1
  const used = new Set(existing.map((item) => item.id))
  while (used.has(`C${seq}`)) {
    seq += 1
  }
  return {
    id: `C${seq}`,
    tag: preset.tag,
    label: preset.shortLabel,
    x: Number(x.toFixed(2)),
    z: Number(z.toFixed(2)),
    width: Number(Math.max(0.35, width).toFixed(2)),
    depth: Number(Math.max(0.35, depth).toFixed(2)),
    isObstacle: preset.isObstacle,
    fireBoost: preset.fireBoost,
    smokeBoost: preset.smokeBoost,
    roomId: options?.roomId ?? null,
    source: options?.source ?? 'manual_box',
  }
}

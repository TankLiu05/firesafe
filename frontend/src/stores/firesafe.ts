import { computed, reactive } from 'vue'
import { scenarios, type ScenarioId, type ScenarioSpec } from '../data/scenarios'

export type FireIntensity = '较小' | '中等' | '猛烈'

export interface SimulationRunSummary {
  scenarioId: ScenarioId
  scenarioName: string
  fireFloor: number
  fireRoomId: string
  fireRoomName: string
  intensity: FireIntensity
  totalPeople: number
  evacuatedPeople: number
  evacuationSeconds: number
  responseSeconds: number
  maxTempC: number
  minVisibilityM: number
  reroutedCount: number
  blockFireDoor: boolean
  congestionEvents: number
  score: number
  grade: '优秀' | '良好' | '待提升'
  timestamp: string
  curvePoints: Array<{ timeLabel: string; evacuated: number; seconds: number }>
  radarScores: {
    response: number
    routing: number
    facility: number
    efficiency: number
    coordination: number
    riskControl: number
  }
  zoneRows: Array<{
    zone: string
    people: number
    time: string
    distance: string
    exit: string
    status: '优秀' | '良好' | '待优化'
  }>
  behaviorAudits: Array<{
    title: string
    detail: string
    severity: 'pass' | 'warn'
  }>
  suggestions: Array<{
    code: string
    title: string
    body: string
    impact: string
  }>
  isLiveRun: boolean
}

const formatSec = (sec: number) => {
  const m = Math.floor(sec / 60)
  const s = Math.round(sec % 60)
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

const formatZhTime = (sec: number) => {
  const m = Math.floor(sec / 60)
  const s = Math.round(sec % 60)
  return `${m}分${String(s).padStart(2, '0')}秒`
}

const buildBaselineSummary = (sc: ScenarioSpec): SimulationRunSummary => {
  const people = sc.defaultPeople
  const totalSec = sc.id === 'edu-building' ? 222 : sc.id === 'community-res' ? 198 : 146
  const fireRoom = sc.rooms.find((r) => r.id === sc.defaultFireRoom) ?? sc.rooms[0]
  return buildSummaryFromParams({
    sc,
    fireFloor: sc.floors >= 2 ? 2 : 1,
    fireRoomId: fireRoom.id,
    intensity: '中等',
    totalPeople: people,
    evacuationSeconds: totalSec,
    maxTempC: 318,
    minVisibilityM: 5.4,
    reroutedCount: 2,
    blockFireDoor: false,
    congestionEvents: 1,
    isLiveRun: false,
  })
}

export function buildSummaryFromParams(params: {
  sc: ScenarioSpec
  fireFloor: number
  fireRoomId: string
  intensity: FireIntensity
  totalPeople: number
  evacuationSeconds: number
  maxTempC: number
  minVisibilityM: number
  reroutedCount: number
  blockFireDoor: boolean
  congestionEvents: number
  isLiveRun: boolean
}): SimulationRunSummary {
  const {
    sc,
    fireFloor,
    fireRoomId,
    intensity,
    totalPeople,
    evacuationSeconds,
    maxTempC,
    minVisibilityM,
    reroutedCount,
    blockFireDoor,
    congestionEvents,
    isLiveRun,
  } = params

  const fireRoom = sc.rooms.find((r) => r.id === fireRoomId) ?? sc.rooms[0]
  const intensityPenalty = intensity === '猛烈' ? 5.8 : intensity === '中等' ? 2.4 : 0.8
  const timePenalty = Math.max(0, (evacuationSeconds - sc.targetTimeSec * 0.72) * 0.065)
  const blockPenalty = blockFireDoor ? 3.2 : 0
  const congestionPenalty = congestionEvents * 1.4
  const score = Number(Math.max(68, Math.min(98.5, 97.4 - intensityPenalty - timePenalty - blockPenalty - congestionPenalty)).toFixed(1))
  const grade = score >= 90 ? '优秀' : score >= 80 ? '良好' : '待提升'

  const responseSeconds = intensity === '猛烈' ? 6.4 : intensity === '中等' ? 8.6 : 10.2

  const curveFractions = [0, 0.14, 0.36, 0.64, 0.88, 1]
  const timeFractions = [0, 0.2, 0.4, 0.6, 0.8, 1]
  const curvePoints = timeFractions.map((tf, idx) => {
    const sec = Math.round(evacuationSeconds * tf)
    return {
      timeLabel: formatSec(sec),
      seconds: sec,
      evacuated: Math.round(totalPeople * curveFractions[idx]),
    }
  })

  const scale = totalPeople / sc.defaultPeople
  const zoneRows = sc.rooms.slice(0, 4).map((room, idx) => {
    const p = Math.max(2, Math.round(room.people * scale))
    const zoneSec = Math.round(evacuationSeconds * (0.58 + idx * 0.13))
    const distM = 46 + idx * 18 + (room.id === fireRoomId ? 14 : 0)
    const exit = sc.exits[idx % sc.exits.length]
    const status: '优秀' | '良好' | '待优化' =
      zoneSec > sc.targetTimeSec * 0.78 || (blockFireDoor && idx === 3)
        ? '待优化'
        : zoneSec < sc.targetTimeSec * 0.55
          ? '优秀'
          : '良好'
    return {
      zone: `${room.name} (${room.id})`,
      people: p,
      time: formatZhTime(zoneSec),
      distance: `${distM}m`,
      exit: exit.name,
      status,
    }
  })

  const radarScores = {
    response: Math.round(98 - responseSeconds * 0.6),
    routing: Math.round(blockFireDoor ? 86 : 94 - congestionEvents * 2),
    facility: Math.round(92 - (intensity === '猛烈' ? 4 : 0)),
    efficiency: Math.round(Math.min(97, Math.max(72, 100 - (evacuationSeconds / sc.targetTimeSec) * 18))),
    coordination: Math.round(90 - congestionEvents * 2.5),
    riskControl: Math.round(score - 1.2),
  }

  const behaviorAudits = [
    {
      title: '首轮应急响应与路径规划',
      detail: `火情触发后 ${responseSeconds}s 完成多传感器确认，FirePath-A* 算法在 42ms 内完成 ${reroutedCount} 条分流路线重算。`,
      severity: 'pass' as const,
    },
    {
      title: '消防设施联动状态',
      detail: `${sc.deviceSummary[0].ok}/${sc.deviceSummary[0].count} 路烟感触发联动报警，机械排烟与应急照明已同步开启。`,
      severity: 'pass' as const,
    },
    {
      title: blockFireDoor ? '防火门熔断失效响应' : '局部通道人流汇集',
      detail: blockFireDoor
        ? '检测到中段防火门失效导致烟气越区，系统已自动阻断高危通道并引导人员绕行备用出口。'
        : `${fireRoom.name} 邻近走廊在峰值时段出现 ${congestionEvents} 处短时排队，建议加强分流引导。`,
      severity: 'warn' as const,
    },
  ]

  const suggestions = [
    {
      code: '01',
      title: `优化 ${fireRoom.name} 邻近分流策略`,
      body: `当 ${fireRoom.id} 处于“${intensity}”火情时，建议将相邻区域 30% 人员提前分流至 ${sc.exits[sc.exits.length - 1].name}，预计可缩短撤离时长约 18 秒。`,
      impact: '疏散效率 +8.2%',
    },
    {
      code: '02',
      title: '强化重点危险源早期感烟覆盖',
      body: `${fireRoom.riskNote}。建议在关键设备上方增设感温/感烟复合探测器，将报警确认时间压缩至 5 秒以内。`,
      impact: '响应速度 +4.6%',
    },
    {
      code: '03',
      title: blockFireDoor ? '检修常闭防火门闭门器与联动模块' : '增设动态地面激光疏散指引',
      body: blockFireDoor
        ? '本次模拟中防火门失效显著加剧烟气蔓延，需将防火门电控释放器纳入月度常态化巡检清单。'
        : '在走廊分叉口部署联动方向指示灯，消除人员在浓烟低能见度下的路径犹豫时间。',
      impact: '滞留风险 -12%',
    },
  ]

  const now = new Date()
  const timestamp = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')} ${now.toLocaleTimeString('zh-CN', { hour12: false })}`

  return {
    scenarioId: sc.id,
    scenarioName: sc.name,
    fireFloor,
    fireRoomId: fireRoom.id,
    fireRoomName: fireRoom.name,
    intensity,
    totalPeople,
    evacuatedPeople: totalPeople,
    evacuationSeconds,
    responseSeconds,
    maxTempC,
    minVisibilityM,
    reroutedCount,
    blockFireDoor,
    congestionEvents,
    score,
    grade,
    timestamp,
    curvePoints,
    radarScores,
    zoneRows,
    behaviorAudits,
    suggestions,
    isLiveRun,
  }
}

export const fireSafeStore = reactive({
  scenarioId: 'edu-building' as ScenarioId,
  // Step 1: Blueprint
  blueprintParsed: false,
  uploadedFileName: '',
  uploadedFileSize: '',
  selectedRoomId: 'R103',
  // Step 2: 3D Building
  buildingGenerated: false,
  activeFloor: 0, // 0 = all floors
  exploded3D: false,
  showRoute3D: true,
  showDevices3D: true,
  showLabels3D: true,
  xrayWalls3D: false,
  qualityMode: 'high' as 'high' | 'lite',
  // Step 3: Simulation
  fireFloor: 2,
  fireRoomId: 'R104',
  intensity: '中等' as FireIntensity,
  peopleCount: 141,
  blockFireDoor: false,
  congestionSim: true,
  voiceEnabled: false,
  simulationCompleted: false,
  // Step 4: Report
  lastReport: buildBaselineSummary(scenarios[0]),
  // Global modals
  showArchitectureModal: false,
  showMiniProgramModal: false,
})

export const currentScenario = computed<ScenarioSpec>(
  () => scenarios.find((s) => s.id === fireSafeStore.scenarioId) ?? scenarios[0],
)

export function selectScenario(id: ScenarioId) {
  const sc = scenarios.find((s) => s.id === id)
  if (!sc) return
  fireSafeStore.scenarioId = id
  fireSafeStore.blueprintParsed = false
  fireSafeStore.uploadedFileName = ''
  fireSafeStore.uploadedFileSize = ''
  fireSafeStore.selectedRoomId = sc.rooms[0]?.id ?? ''
  fireSafeStore.activeFloor = 0
  fireSafeStore.fireFloor = sc.floors >= 2 ? 2 : 1
  fireSafeStore.fireRoomId = sc.defaultFireRoom
  fireSafeStore.peopleCount = sc.defaultPeople
  fireSafeStore.simulationCompleted = false
  fireSafeStore.lastReport = buildBaselineSummary(sc)
}

export function getScenarioById(id: ScenarioId) {
  return scenarios.find((s) => s.id === id) ?? scenarios[0]
}

export type RiskLevel = '安全' | '关注' | '危险'

export const rooms = [
  { id: 'R101', name: '多媒体教室 A', type: '教室', x: 30, y: 45, w: 170, h: 125, people: 32 },
  { id: 'R102', name: '多媒体教室 B', type: '教室', x: 30, y: 205, w: 170, h: 125, people: 28 },
  { id: 'R103', name: '计算机实验室', type: '实验室', x: 260, y: 45, w: 195, h: 125, people: 42 },
  { id: 'R104', name: '网络设备间', type: '设备间', x: 260, y: 205, w: 195, h: 125, people: 3 },
  { id: 'R105', name: '教师办公室', type: '办公室', x: 515, y: 45, w: 175, h: 125, people: 12 },
  { id: 'R106', name: '创新工作室', type: '实验室', x: 515, y: 205, w: 175, h: 125, people: 24 },
]

export const devices = [
  { type: '烟感', count: 18, ok: 18, color: '#35d6ff' },
  { type: '喷淋', count: 32, ok: 31, color: '#6f7cff' },
  { type: '消防栓', count: 6, ok: 6, color: '#ff5577' },
  { type: '安全出口', count: 4, ok: 4, color: '#2be0a5' },
]

export const timeline = [
  { time: '00:00', title: '火情触发', text: '二层网络设备间烟雾浓度异常', tone: 'danger' },
  { time: '00:08', title: 'AI 确认火情', text: '多传感器融合置信度 96.8%', tone: 'danger' },
  { time: '00:12', title: '路径规划完成', text: '生成 3 条分流疏散路线', tone: 'cyan' },
  { time: '01:26', title: '首批人员撤离', text: '西侧安全出口完成 47 人疏散', tone: 'green' },
  { time: '03:42', title: '全部撤离完成', text: '141 人安全抵达集合点', tone: 'green' },
]

export const reportRows = [
  { zone: '一层东区', people: 38, time: '2分18秒', distance: '64m', exit: '东侧出口', status: '优秀' },
  { zone: '一层西区', people: 35, time: '2分42秒', distance: '71m', exit: '西侧出口', status: '良好' },
  { zone: '二层东区', people: 36, time: '3分16秒', distance: '92m', exit: '东侧出口', status: '良好' },
  { zone: '二层西区', people: 32, time: '3分42秒', distance: '108m', exit: '西侧出口', status: '待优化' },
]

export type ScenarioId = 'edu-building' | 'community-res' | 'sme-office'

export type DeviceCategory = 'smoke' | 'sprinkler' | 'hydrant' | 'extinguisher' | 'fireDoor' | 'exhaust'

export interface RoomSpec {
  id: string
  name: string
  type: string
  x: number
  y: number
  w: number
  h: number
  people: number
  area: number
  riskNote: string
  door: { x: number; y: number; orientation: 'h' | 'v' }
}

export interface CorridorRect {
  x: number
  y: number
  w: number
  h: number
}

export interface ExitSpec {
  id: string
  name: string
  x: number
  y: number
  side: 'left' | 'right' | 'top' | 'bottom'
  nodeId: string
  capacity: number
}

export interface DeviceNode {
  id: string
  type: DeviceCategory
  label: string
  x: number
  y: number
  status: 'normal' | 'warning' | 'fault'
  zone: string
}

export interface NavNode {
  id: string
  x: number
  y: number
  kind: 'room' | 'corridor' | 'stair' | 'exit'
  roomId?: string
  label: string
}

export interface NavEdge {
  from: string
  to: string
  width: number
  isFireDoor?: boolean
  doorLabel?: string
}

export interface DeviceSummary {
  type: string
  category: DeviceCategory
  count: number
  ok: number
  color: string
}

export interface ScenarioSpec {
  id: ScenarioId
  name: string
  shortName: string
  categoryLabel: string
  subtitle: string
  floors: number
  floorNames: string[]
  area: number
  defaultPeople: number
  minPeople: number
  maxPeople: number
  targetTimeSec: number
  cadFileName: string
  cadFileSize: string
  cadSpec: string
  defaultFireRoom: string
  fireCauses: Record<string, { title: string; detail: string }>
  outerBounds: { x: number; y: number; w: number; h: number }
  corridors: CorridorRect[]
  rooms: RoomSpec[]
  exits: ExitSpec[]
  devices: DeviceNode[]
  deviceSummary: DeviceSummary[]
  navNodes: NavNode[]
  navEdges: NavEdge[]
  wallSegments: number
  doorWindowCount: number
  complianceStandard: string
}

export const scenarios: ScenarioSpec[] = [
  {
    id: 'edu-building',
    name: '信息工程教学楼',
    shortName: '校园教学楼',
    categoryLabel: '校园高频演练场景',
    subtitle: '3 层框架结构 · 教室/实验室密集 · 多出口分流',
    floors: 3,
    floorNames: ['一层 · 公共教学与入口层', '二层 · 实验实训核心层', '三层 · 智慧教室与教研层'],
    area: 2860,
    defaultPeople: 141,
    minPeople: 60,
    maxPeople: 220,
    targetTimeSec: 300,
    cadFileName: '河北建院_信息工程教学楼_标准层.dwg',
    cadFileSize: '2.84 MB',
    cadSpec: 'AutoCAD 2018 · GB 55037-2022',
    defaultFireRoom: 'R104',
    fireCauses: {
      R104: { title: '机柜配电线路过载短路', detail: '高热释放速率 · 伴随电缆绝缘烟雾' },
      R103: { title: '实验台电源插排打火引燃', detail: '设备密集 · 需优先切断强电' },
      R106: { title: '焊接工作台余热引燃耗材', detail: '局部明火蔓延 · 邻近东侧通道' },
      R101: { title: '多媒体讲台设备异常发热', detail: '人员较多 · 需防门口踩踏拥堵' },
    },
    outerBounds: { x: 25, y: 35, w: 680, h: 310 },
    corridors: [
      { x: 25, y: 168, w: 680, h: 44 },
      { x: 225, y: 212, w: 44, h: 133 },
    ],
    rooms: [
      {
        id: 'R101', name: '多媒体教室 A', type: '阶梯教室', x: 25, y: 35, w: 200, h: 133,
        people: 32, area: 148, riskNote: '桌椅密集，前门疏散需分流',
        door: { x: 180, y: 168, orientation: 'h' },
      },
      {
        id: 'R103', name: '计算机实验室', type: '专业实验室', x: 225, y: 35, w: 245, h: 133,
        people: 42, area: 186, riskNote: '终端设备多，强电负荷高',
        door: { x: 345, y: 168, orientation: 'h' },
      },
      {
        id: 'R105', name: '教师办公室', type: '办公空间', x: 470, y: 35, w: 235, h: 133,
        people: 12, area: 112, riskNote: '资料纸张较多，火灾荷载中等',
        door: { x: 540, y: 168, orientation: 'h' },
      },
      {
        id: 'R102', name: '多媒体教室 B', type: '标准教室', x: 25, y: 212, w: 200, h: 133,
        people: 28, area: 142, riskNote: '靠近西侧出口与南侧楼梯',
        door: { x: 175, y: 212, orientation: 'h' },
      },
      {
        id: 'R104', name: '网络设备间', type: '重点设备间', x: 269, y: 212, w: 201, h: 133,
        people: 3, area: 76, riskNote: 'UPS 与交换机集群，易发电气火情',
        door: { x: 365, y: 212, orientation: 'h' },
      },
      {
        id: 'R106', name: '创新工作室', type: '创客实验室', x: 470, y: 212, w: 235, h: 133,
        people: 24, area: 138, riskNote: '含电子实训台与3D打印设备',
        door: { x: 550, y: 212, orientation: 'h' },
      },
    ],
    exits: [
      { id: 'EXIT-W', name: '西侧安全出口 A', x: 25, y: 190, side: 'left', nodeId: 'exit-w', capacity: 65 },
      { id: 'EXIT-E', name: '东侧安全出口 B', x: 705, y: 190, side: 'right', nodeId: 'exit-e', capacity: 65 },
      { id: 'EXIT-S', name: '南侧楼梯出口 C', x: 247, y: 345, side: 'bottom', nodeId: 'exit-s', capacity: 55 },
    ],
    devices: [
      { id: 'SD-01', type: 'smoke', label: '光电烟感 SD-01', x: 125, y: 95, status: 'normal', zone: 'R101' },
      { id: 'SD-02', type: 'smoke', label: '光电烟感 SD-02', x: 345, y: 95, status: 'normal', zone: 'R103' },
      { id: 'SD-03', type: 'smoke', label: '光电烟感 SD-03', x: 585, y: 95, status: 'normal', zone: 'R105' },
      { id: 'SD-04', type: 'smoke', label: '光电烟感 SD-04', x: 125, y: 275, status: 'normal', zone: 'R102' },
      { id: 'SD-05', type: 'smoke', label: '感烟/温复合探测 SD-05', x: 370, y: 275, status: 'normal', zone: 'R104' },
      { id: 'SD-06', type: 'smoke', label: '光电烟感 SD-06', x: 585, y: 275, status: 'normal', zone: 'R106' },
      { id: 'SD-07', type: 'smoke', label: '走廊烟感 SD-07', x: 247, y: 190, status: 'normal', zone: '走廊西' },
      { id: 'SD-08', type: 'smoke', label: '走廊烟感 SD-08', x: 510, y: 190, status: 'normal', zone: '走廊东' },
      { id: 'SP-01', type: 'sprinkler', label: '闭式喷淋头 SP-01', x: 80, y: 65, status: 'normal', zone: 'R101' },
      { id: 'SP-02', type: 'sprinkler', label: '闭式喷淋头 SP-02', x: 295, y: 65, status: 'normal', zone: 'R103' },
      { id: 'SP-03', type: 'sprinkler', label: '闭式喷淋头 SP-03', x: 420, y: 65, status: 'normal', zone: 'R103' },
      { id: 'SP-04', type: 'sprinkler', label: '闭式喷淋头 SP-04', x: 635, y: 65, status: 'normal', zone: 'R105' },
      { id: 'SP-05', type: 'sprinkler', label: '高压水雾喷淋 SP-05', x: 325, y: 245, status: 'warning', zone: 'R104' },
      { id: 'SP-06', type: 'sprinkler', label: '闭式喷淋头 SP-06', x: 635, y: 245, status: 'normal', zone: 'R106' },
      { id: 'HY-01', type: 'hydrant', label: '室内消火栓 HY-01', x: 110, y: 175, status: 'normal', zone: '走廊西' },
      { id: 'HY-02', type: 'hydrant', label: '室内消火栓 HY-02', x: 472, y: 175, status: 'normal', zone: '走廊中' },
      { id: 'EX-01', type: 'extinguisher', label: '干粉灭火器箱 EX-01', x: 215, y: 204, status: 'normal', zone: '走廊西' },
      { id: 'EX-02', type: 'extinguisher', label: '二氧化碳灭火器 EX-02', x: 405, y: 204, status: 'normal', zone: 'R104外' },
      { id: 'EX-03', type: 'extinguisher', label: '干粉灭火器箱 EX-03', x: 655, y: 204, status: 'normal', zone: '走廊东' },
      { id: 'FD-01', type: 'fireDoor', label: '甲级防火门 FD-01', x: 370, y: 190, status: 'normal', zone: '防火分区界' },
      { id: 'VH-01', type: 'exhaust', label: '机械排烟口 VH-01', x: 160, y: 190, status: 'normal', zone: '走廊西' },
      { id: 'VH-02', type: 'exhaust', label: '机械排烟口 VH-02', x: 585, y: 190, status: 'normal', zone: '走廊东' },
    ],
    deviceSummary: [
      { type: '烟感探测器', category: 'smoke', count: 18, ok: 18, color: '#38bdf8' },
      { type: '自动喷淋头', category: 'sprinkler', count: 32, ok: 31, color: '#818cf8' },
      { type: '室内消火栓', category: 'hydrant', count: 6, ok: 6, color: '#fb7185' },
      { type: '安全疏散出口', category: 'fireDoor', count: 4, ok: 4, color: '#34d399' },
    ],
    navNodes: [
      { id: 'r101', x: 125, y: 102, kind: 'room', roomId: 'R101', label: '多媒体教室 A' },
      { id: 'r103', x: 345, y: 102, kind: 'room', roomId: 'R103', label: '计算机实验室' },
      { id: 'r105', x: 585, y: 102, kind: 'room', roomId: 'R105', label: '教师办公室' },
      { id: 'r102', x: 125, y: 278, kind: 'room', roomId: 'R102', label: '多媒体教室 B' },
      { id: 'r104', x: 365, y: 278, kind: 'room', roomId: 'R104', label: '网络设备间' },
      { id: 'r106', x: 585, y: 278, kind: 'room', roomId: 'R106', label: '创新工作室' },
      { id: 'c-w', x: 110, y: 190, kind: 'corridor', label: '西走廊节点' },
      { id: 'c-junc', x: 247, y: 190, kind: 'corridor', label: '十字分流节点' },
      { id: 'c-mid', x: 365, y: 190, kind: 'corridor', label: '中走廊节点' },
      { id: 'c-e1', x: 485, y: 190, kind: 'corridor', label: '东中节点' },
      { id: 'c-e2', x: 585, y: 190, kind: 'corridor', label: '东走廊节点' },
      { id: 'c-s1', x: 247, y: 278, kind: 'stair', label: '南楼梯前室' },
      { id: 'exit-w', x: 25, y: 190, kind: 'exit', label: '西侧安全出口 A' },
      { id: 'exit-e', x: 705, y: 190, kind: 'exit', label: '东侧安全出口 B' },
      { id: 'exit-s', x: 247, y: 345, kind: 'exit', label: '南侧楼梯出口 C' },
    ],
    navEdges: [
      { from: 'r101', to: 'c-w', width: 2.0 },
      { from: 'r102', to: 'c-w', width: 2.0 },
      { from: 'r103', to: 'c-mid', width: 2.2 },
      { from: 'r104', to: 'c-mid', width: 1.6 },
      { from: 'r105', to: 'c-e2', width: 1.8 },
      { from: 'r106', to: 'c-e2', width: 2.0 },
      { from: 'exit-w', to: 'c-w', width: 2.8 },
      { from: 'c-w', to: 'c-junc', width: 2.8 },
      { from: 'c-junc', to: 'c-mid', width: 2.8, isFireDoor: true, doorLabel: '中段防火门' },
      { from: 'c-mid', to: 'c-e1', width: 2.8 },
      { from: 'c-e1', to: 'c-e2', width: 2.8 },
      { from: 'c-e2', to: 'exit-e', width: 2.8 },
      { from: 'c-junc', to: 'c-s1', width: 2.4 },
      { from: 'c-s1', to: 'exit-s', width: 2.4 },
    ],
    wallSegments: 24,
    doorWindowCount: 18,
    complianceStandard: 'GB 55037-2022 教育建筑防火通用规范',
  },
  {
    id: 'community-res',
    name: '朝阳社区 3 号住宅楼',
    shortName: '社区居民楼',
    categoryLabel: '社区高层住宅场景',
    subtitle: '6 层标准住宅 · 一梯四户核心筒 · 老人儿童疏散权重',
    floors: 6,
    floorNames: ['一层 · 单元大堂', '二层 · 标准住宅层', '三层 · 演练推演层', '四层 · 标准住宅层', '五层 · 标准住宅层', '六层 · 顶层住户'],
    area: 1920,
    defaultPeople: 86,
    minPeople: 40,
    maxPeople: 150,
    targetTimeSec: 270,
    cadFileName: '朝阳社区_3号楼_标准住宅层.dxf',
    cadFileSize: '1.96 MB',
    cadSpec: 'DXF R2013 · 社区智慧消防标准',
    defaultFireRoom: 'A302',
    fireCauses: {
      A302: { title: '电动自行车电池入户充电自燃', detail: '爆燃风险高 · 浓烟迅速封锁入户门' },
      A301: { title: '厨房燃气灶具干烧引燃抽油烟机', detail: '明火沿排风管道蔓延风险' },
      A305: { title: '强弱电管井老化短路阴燃', detail: '垂直竖井拔烟效应 · 需封堵防火门' },
      A304: { title: '客厅取暖器覆盖织物起火', detail: '夜间睡眠时段高危情境' },
    },
    outerBounds: { x: 45, y: 35, w: 640, h: 310 },
    corridors: [
      { x: 290, y: 35, w: 150, h: 310 },
      { x: 240, y: 165, w: 250, h: 50 },
    ],
    rooms: [
      {
        id: 'A301', name: '301 东侧北户', type: '三室住宅', x: 45, y: 35, w: 245, h: 130,
        people: 22, area: 108, riskNote: '含高龄老人住户，疏散速度偏慢',
        door: { x: 290, y: 110, orientation: 'v' },
      },
      {
        id: 'A302', name: '302 西侧北户', type: '两室住宅', x: 440, y: 35, w: 245, h: 130,
        people: 20, area: 88, riskNote: '租户较多，通道内偶有杂物堆放',
        door: { x: 440, y: 110, orientation: 'v' },
      },
      {
        id: 'A303', name: '303 东侧南户', type: '三室住宅', x: 45, y: 215, w: 245, h: 130,
        people: 24, area: 112, riskNote: '阳台朝南，靠近东侧疏散前室',
        door: { x: 290, y: 265, orientation: 'v' },
      },
      {
        id: 'A304', name: '304 西侧南户', type: '两室住宅', x: 440, y: 215, w: 245, h: 130,
        people: 18, area: 92, riskNote: '临近防火前室，逃生路径较短',
        door: { x: 440, y: 265, orientation: 'v' },
      },
      {
        id: 'A305', name: '强弱电管井间', type: '设备竖井', x: 315, y: 70, w: 100, h: 65,
        people: 2, area: 16, riskNote: '楼层垂直贯穿竖井，烟囱效应强',
        door: { x: 365, y: 135, orientation: 'h' },
      },
    ],
    exits: [
      { id: 'STAIR-N', name: '北侧防烟楼梯间', x: 365, y: 35, side: 'top', nodeId: 'exit-n', capacity: 55 },
      { id: 'STAIR-S', name: '南侧剪刀楼梯间', x: 365, y: 345, side: 'bottom', nodeId: 'exit-s', capacity: 60 },
    ],
    devices: [
      { id: 'SD-11', type: 'smoke', label: '独立式烟感 SD-11', x: 165, y: 95, status: 'normal', zone: 'A301' },
      { id: 'SD-12', type: 'smoke', label: '独立式烟感 SD-12', x: 560, y: 95, status: 'normal', zone: 'A302' },
      { id: 'SD-13', type: 'smoke', label: '独立式烟感 SD-13', x: 165, y: 280, status: 'normal', zone: 'A303' },
      { id: 'SD-14', type: 'smoke', label: '独立式烟感 SD-14', x: 560, y: 280, status: 'normal', zone: 'A304' },
      { id: 'SD-15', type: 'smoke', label: '核心筒烟感 SD-15', x: 365, y: 190, status: 'normal', zone: '电梯前室' },
      { id: 'HY-11', type: 'hydrant', label: '消火栓立管 HY-11', x: 300, y: 190, status: 'normal', zone: '前室西' },
      { id: 'HY-12', type: 'hydrant', label: '消火栓立管 HY-12', x: 425, y: 190, status: 'normal', zone: '前室东' },
      { id: 'EX-11', type: 'extinguisher', label: '楼道灭火器箱 EX-11', x: 300, y: 230, status: 'normal', zone: '南前室' },
      { id: 'FD-11', type: 'fireDoor', label: '常闭防火门 FD-11', x: 365, y: 155, status: 'normal', zone: '北前室' },
      { id: 'VH-11', type: 'exhaust', label: '正压送风口 VH-11', x: 365, y: 295, status: 'normal', zone: '南楼梯间' },
    ],
    deviceSummary: [
      { type: '联网烟感', category: 'smoke', count: 14, ok: 14, color: '#38bdf8' },
      { type: '前室喷淋', category: 'sprinkler', count: 18, ok: 18, color: '#818cf8' },
      { type: '楼道消火栓', category: 'hydrant', count: 6, ok: 6, color: '#fb7185' },
      { type: '防烟楼梯门', category: 'fireDoor', count: 6, ok: 5, color: '#34d399' },
    ],
    navNodes: [
      { id: 'a301', x: 165, y: 102, kind: 'room', roomId: 'A301', label: '301 东侧北户' },
      { id: 'a302', x: 560, y: 102, kind: 'room', roomId: 'A302', label: '302 西侧北户' },
      { id: 'a303', x: 165, y: 278, kind: 'room', roomId: 'A303', label: '303 东侧南户' },
      { id: 'a304', x: 560, y: 278, kind: 'room', roomId: 'A304', label: '304 西侧南户' },
      { id: 'a305', x: 365, y: 102, kind: 'room', roomId: 'A305', label: '强弱电管井间' },
      { id: 'c-n', x: 365, y: 150, kind: 'corridor', label: '北前室通道' },
      { id: 'c-mid', x: 365, y: 190, kind: 'corridor', label: '电梯厅中央' },
      { id: 'c-w', x: 290, y: 190, kind: 'corridor', label: '西侧入户廊' },
      { id: 'c-e', x: 440, y: 190, kind: 'corridor', label: '东侧入户廊' },
      { id: 'c-s', x: 365, y: 265, kind: 'corridor', label: '南前室通道' },
      { id: 'exit-n', x: 365, y: 35, kind: 'exit', label: '北侧防烟楼梯间' },
      { id: 'exit-s', x: 365, y: 345, kind: 'exit', label: '南侧剪刀楼梯间' },
    ],
    navEdges: [
      { from: 'a301', to: 'c-w', width: 1.6 },
      { from: 'a303', to: 'c-w', width: 1.6 },
      { from: 'a302', to: 'c-e', width: 1.6 },
      { from: 'a304', to: 'c-e', width: 1.6 },
      { from: 'a305', to: 'c-n', width: 1.2 },
      { from: 'c-w', to: 'c-mid', width: 2.2 },
      { from: 'c-e', to: 'c-mid', width: 2.2 },
      { from: 'c-mid', to: 'c-n', width: 2.2, isFireDoor: true, doorLabel: '北防烟前室门' },
      { from: 'c-mid', to: 'c-s', width: 2.4 },
      { from: 'c-n', to: 'exit-n', width: 2.2 },
      { from: 'c-s', to: 'exit-s', width: 2.4 },
    ],
    wallSegments: 20,
    doorWindowCount: 15,
    complianceStandard: 'GB 55037-2022 高层民用建筑防火规范',
  },
  {
    id: 'sme-office',
    name: '科创孵化器 B 座办公区',
    shortName: '小微企业办公',
    categoryLabel: '小微企业典型场景',
    subtitle: '2 层开放式办公 · 玻璃隔断通透 · 消防设施点位清晰',
    floors: 2,
    floorNames: ['一层 · 创客联合办公区', '二层 · 路演与核心研发区'],
    area: 1240,
    defaultPeople: 64,
    minPeople: 30,
    maxPeople: 110,
    targetTimeSec: 210,
    cadFileName: '科创孵化器B座_二层装修消防图.pdf',
    cadFileSize: '1.42 MB',
    cadSpec: '矢量 PDF · 装修消防验收底图',
    defaultFireRoom: 'B203',
    fireCauses: {
      B203: { title: '茶水间大功率电器超负荷起火', detail: '紧邻开放工位 · 烟气快速横向扩散' },
      B204: { title: '档案服务器机柜蓄电池热失控', detail: '密闭空间 · 释放有毒浓烟' },
      B201: { title: '开放工位插线板串联过载', detail: '工位密集 · 需引导双出口分流' },
      B202: { title: '路演厅投影仪散热故障起火', detail: '密闭会议空间 · 需开启应急广播' },
    },
    outerBounds: { x: 35, y: 40, w: 660, h: 300 },
    corridors: [
      { x: 35, y: 175, w: 660, h: 42 },
      { x: 335, y: 40, w: 46, h: 300 },
    ],
    rooms: [
      {
        id: 'B201', name: '开放工位区', type: '开放办公', x: 35, y: 40, w: 300, h: 135,
        people: 28, area: 245, riskNote: '工位密度高，桌面用电设备多',
        door: { x: 185, y: 175, orientation: 'h' },
      },
      {
        id: 'B202', name: '会议路演厅', type: '多功能厅', x: 381, y: 40, w: 314, h: 135,
        people: 18, area: 168, riskNote: '无自然采光，依赖应急照明引导',
        door: { x: 520, y: 175, orientation: 'h' },
      },
      {
        id: 'B203', name: '茶水打印区', type: '辅助用房', x: 35, y: 217, w: 165, h: 123,
        people: 5, area: 48, riskNote: '饮水机/微波炉/激光打印机集中',
        door: { x: 120, y: 217, orientation: 'h' },
      },
      {
        id: 'B204', name: '弱电档案室', type: '重点机房', x: 200, y: 217, w: 135, h: 123,
        people: 2, area: 38, riskNote: '纸质合同与小型机柜并存',
        door: { x: 268, y: 217, orientation: 'h' },
      },
      {
        id: 'B205', name: '研发独立间', type: '研发办公', x: 381, y: 217, w: 314, h: 123,
        people: 11, area: 145, riskNote: '玻璃隔断，靠近东侧疏散出口',
        door: { x: 520, y: 217, orientation: 'h' },
      },
    ],
    exits: [
      { id: 'EXIT-MAIN', name: '西侧正门主出口', x: 35, y: 196, side: 'left', nodeId: 'exit-w', capacity: 55 },
      { id: 'EXIT-FIRE', name: '北侧消防通道', x: 358, y: 40, side: 'top', nodeId: 'exit-n', capacity: 50 },
      { id: 'EXIT-EAST', name: '东侧安全出口', x: 695, y: 196, side: 'right', nodeId: 'exit-e', capacity: 50 },
    ],
    devices: [
      { id: 'SD-21', type: 'smoke', label: '智能烟感 SD-21', x: 180, y: 105, status: 'normal', zone: 'B201' },
      { id: 'SD-22', type: 'smoke', label: '智能烟感 SD-22', x: 540, y: 105, status: 'normal', zone: 'B202' },
      { id: 'SD-23', type: 'smoke', label: '智能烟感 SD-23', x: 115, y: 278, status: 'normal', zone: 'B203' },
      { id: 'SD-24', type: 'smoke', label: '温感探测器 SD-24', x: 268, y: 278, status: 'normal', zone: 'B204' },
      { id: 'SD-25', type: 'smoke', label: '智能烟感 SD-25', x: 540, y: 278, status: 'normal', zone: 'B205' },
      { id: 'SP-21', type: 'sprinkler', label: '喷淋头 SP-21', x: 100, y: 75, status: 'normal', zone: 'B201' },
      { id: 'SP-22', type: 'sprinkler', label: '喷淋头 SP-22', x: 460, y: 75, status: 'normal', zone: 'B202' },
      { id: 'SP-23', type: 'sprinkler', label: '气体灭火喷头 SP-23', x: 268, y: 245, status: 'normal', zone: 'B204' },
      { id: 'HY-21', type: 'hydrant', label: '组合消火栓 HY-21', x: 344, y: 150, status: 'normal', zone: '中走廊' },
      { id: 'EX-21', type: 'extinguisher', label: '灭火器点位 EX-21', x: 75, y: 208, status: 'normal', zone: '西走廊' },
      { id: 'EX-22', type: 'extinguisher', label: '灭火器点位 EX-22', x: 625, y: 208, status: 'normal', zone: '东走廊' },
      { id: 'FD-21', type: 'fireDoor', label: '防火隔断门 FD-21', x: 358, y: 196, status: 'normal', zone: '中央十字' },
    ],
    deviceSummary: [
      { type: '无线烟感', category: 'smoke', count: 12, ok: 12, color: '#38bdf8' },
      { type: '自动喷淋', category: 'sprinkler', count: 18, ok: 18, color: '#818cf8' },
      { type: '消火栓/灭火器', category: 'hydrant', count: 5, ok: 5, color: '#fb7185' },
      { type: '疏散出口', category: 'fireDoor', count: 3, ok: 3, color: '#34d399' },
    ],
    navNodes: [
      { id: 'b201', x: 185, y: 105, kind: 'room', roomId: 'B201', label: '开放工位区' },
      { id: 'b202', x: 520, y: 105, kind: 'room', roomId: 'B202', label: '会议路演厅' },
      { id: 'b203', x: 120, y: 278, kind: 'room', roomId: 'B203', label: '茶水打印区' },
      { id: 'b204', x: 268, y: 278, kind: 'room', roomId: 'B204', label: '弱电档案室' },
      { id: 'b205', x: 520, y: 278, kind: 'room', roomId: 'B205', label: '研发独立间' },
      { id: 'c-w', x: 120, y: 196, kind: 'corridor', label: '西办公廊' },
      { id: 'c-wm', x: 268, y: 196, kind: 'corridor', label: '西中通道' },
      { id: 'c-mid', x: 358, y: 196, kind: 'corridor', label: '中央十字口' },
      { id: 'c-n', x: 358, y: 105, kind: 'corridor', label: '北消防廊' },
      { id: 'c-e', x: 520, y: 196, kind: 'corridor', label: '东办公廊' },
      { id: 'exit-w', x: 35, y: 196, kind: 'exit', label: '西侧正门主出口' },
      { id: 'exit-n', x: 358, y: 40, kind: 'exit', label: '北侧消防通道' },
      { id: 'exit-e', x: 695, y: 196, kind: 'exit', label: '东侧安全出口' },
    ],
    navEdges: [
      { from: 'b201', to: 'c-w', width: 2.2 },
      { from: 'b203', to: 'c-w', width: 1.8 },
      { from: 'b204', to: 'c-wm', width: 1.4 },
      { from: 'b202', to: 'c-e', width: 2.0 },
      { from: 'b205', to: 'c-e', width: 2.0 },
      { from: 'exit-w', to: 'c-w', width: 2.6 },
      { from: 'c-w', to: 'c-wm', width: 2.6 },
      { from: 'c-wm', to: 'c-mid', width: 2.6 },
      { from: 'c-mid', to: 'c-e', width: 2.6, isFireDoor: true, doorLabel: '中央防火隔断' },
      { from: 'c-e', to: 'exit-e', width: 2.6 },
      { from: 'c-mid', to: 'c-n', width: 2.2 },
      { from: 'c-n', to: 'exit-n', width: 2.2 },
    ],
    wallSegments: 19,
    doorWindowCount: 14,
    complianceStandard: 'GB 55037-2022 商业办公安全疏散规范',
  },
]

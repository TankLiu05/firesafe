<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { Activity, ArrowRight, Building2, Clock3, Cpu, MapPinned, Radio, ShieldCheck, Users } from 'lucide-vue-next'
import CadPlan from '../components/CadPlan.vue'
import MetricCard from '../components/MetricCard.vue'
import SectionTitle from '../components/SectionTitle.vue'
import { devices } from '../data/demo'

const deviceRows = devices.map((device) => {
  const ratio = device.ok / device.count
  const status = ratio === 1 ? 'ok' : ratio >= 0.5 ? 'warn' : 'danger'
  return { ...device, status, percent: Math.round(ratio * 100) }
})

const statusText = (status: string) => status === 'ok' ? '正常' : status === 'warn' ? '关注' : '异常'

/* 设备气泡：直径映射设备数量；可拖动，也可聚焦后用方向键移动（Shift 加速） */
const bubbleSize = (count: number) => count >= 30 ? 152 : count >= 15 ? 126 : count >= 5 ? 102 : 86
const INITIAL_POS = [[50, 4], [3, 12], [8, 62], [56, 66]]
const bubbleBox = ref<HTMLElement | null>(null)
const bubblePos = ref<({ x: number; y: number } | null)[]>(deviceRows.map(() => null))
let dragCtx: { idx: number; startX: number; startY: number; ox: number; oy: number; el: HTMLElement } | null = null

const clampPos = (x: number, y: number, size: number) => {
  const box = bubbleBox.value
  if (!box) return { x, y }
  return {
    x: Math.round(Math.min(Math.max(0, x), Math.max(0, box.clientWidth - size))),
    y: Math.round(Math.min(Math.max(0, y), Math.max(0, box.clientHeight - size))),
  }
}

const lastBox = { w: 0, h: 0 }

const initBubbles = () => {
  const box = bubbleBox.value
  if (!box || !box.clientWidth || !box.clientHeight) return
  bubblePos.value = deviceRows.map((device, i) => clampPos(
    box.clientWidth * INITIAL_POS[i][0] / 100,
    box.clientHeight * INITIAL_POS[i][1] / 100,
    bubbleSize(device.count),
  ))
  lastBox.w = box.clientWidth
  lastBox.h = box.clientHeight
}

/* 容器尺寸变化时按比例平移再夹紧，避免瞬时窄布局把气泡挤到一起 */
const relayoutBubbles = () => {
  const box = bubbleBox.value
  if (!box || !box.clientWidth || !box.clientHeight) return
  const sx = lastBox.w ? box.clientWidth / lastBox.w : 1
  const sy = lastBox.h ? box.clientHeight / lastBox.h : 1
  bubblePos.value = bubblePos.value.map((pos, i) => pos
    ? clampPos(pos.x * sx, pos.y * sy, bubbleSize(deviceRows[i].count))
    : pos)
  lastBox.w = box.clientWidth
  lastBox.h = box.clientHeight
}

const bubbleStyle = (i: number) => {
  const pos = bubblePos.value[i]
  return {
    '--bs': `${bubbleSize(deviceRows[i].count)}px`,
    '--bx': pos ? `${pos.x}px` : `${INITIAL_POS[i][0]}%`,
    '--by': pos ? `${pos.y}px` : `${INITIAL_POS[i][1]}%`,
  }
}

const onBubbleDrag = (event: PointerEvent) => {
  if (!dragCtx) return
  const { idx, startX, startY, ox, oy } = dragCtx
  bubblePos.value[idx] = clampPos(ox + event.clientX - startX, oy + event.clientY - startY, bubbleSize(deviceRows[idx].count))
}

const endBubbleDrag = () => {
  dragCtx?.el.classList.remove('dragging')
  dragCtx = null
  window.removeEventListener('pointermove', onBubbleDrag)
  window.removeEventListener('pointerup', endBubbleDrag)
  window.removeEventListener('pointercancel', endBubbleDrag)
}

const startBubbleDrag = (event: PointerEvent, i: number) => {
  if (event.pointerType === 'mouse' && event.button !== 0) return
  const pos = bubblePos.value[i]
  if (!pos) return
  event.preventDefault()
  const el = event.currentTarget as HTMLElement
  dragCtx = { idx: i, startX: event.clientX, startY: event.clientY, ox: pos.x, oy: pos.y, el }
  el.classList.add('dragging')
  try { el.setPointerCapture(event.pointerId) } catch { /* 指针已释放时忽略 */ }
  window.addEventListener('pointermove', onBubbleDrag)
  window.addEventListener('pointerup', endBubbleDrag)
  window.addEventListener('pointercancel', endBubbleDrag)
}

const nudgeBubble = (event: KeyboardEvent, i: number) => {
  const pos = bubblePos.value[i]
  if (!pos) return
  const step = event.shiftKey ? 32 : 8
  const moves: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }
  const move = moves[event.key]
  if (!move) return
  event.preventDefault()
  bubblePos.value[i] = clampPos(pos.x + move[0], pos.y + move[1], bubbleSize(deviceRows[i].count))
}

const now = ref(new Date())
let timer = 0
let resizeObserver: ResizeObserver | null = null
onMounted(() => {
  timer = window.setInterval(() => { now.value = new Date() }, 1000)
  nextTick(() => {
    initBubbles()
    resizeObserver = new ResizeObserver(() => { relayoutBubbles() })
    if (bubbleBox.value) resizeObserver.observe(bubbleBox.value)
  })
})
onBeforeUnmount(() => {
  window.clearInterval(timer)
  resizeObserver?.disconnect()
  endBubbleDrag()
})

const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
const floatBlob = (event: MouseEvent) => {
  if (reduceMotion) return
  const blob = event.currentTarget as HTMLElement
  blob.style.setProperty('--drift-x', `${Math.round((Math.random() - .5) * 180)}px`)
  blob.style.setProperty('--drift-y', `${Math.round((Math.random() - .5) * 140)}px`)
  blob.style.setProperty('--blob-scale', (0.9 + Math.random() * 0.25).toFixed(2))
}
</script>

<template>
  <div class="dashboard page-content">
    <section class="hero-banner">
      <div class="hero-blobs" aria-hidden="true"><i @click="floatBlob"></i><i @click="floatBlob"></i><i @click="floatBlob"></i></div>
      <div class="hero-copy">
        <div class="eyebrow"><span></span>FireSafe 消防逃生智能推演系统</div>
        <h2>教学楼消防疏散<br /><span>数字化推演与评估</span></h2>
        <div class="hero-actions">
          <RouterLink to="/blueprint" class="primary-button">开始全流程推演 <ArrowRight :size="17" /></RouterLink>
        </div>
      </div>
      <div class="hero-time"><b>{{ now.toLocaleTimeString('zh-CN', { hour12: false }) }}</b><span>{{ now.toLocaleDateString('zh-CN') }} · 实时态势</span></div>
    </section>

    <section class="workflow panel">
      <div class="workflow-steps">
        <RouterLink to="/blueprint"><div class="workflow-icon"><MapPinned /></div><div><b>AI 图纸解析</b><span>智能识别建筑空间与消防设施</span></div><ArrowRight /></RouterLink>
        <RouterLink to="/building"><div class="workflow-icon"><Building2 /></div><div><b>三维模型生成</b><span>一键构建可交互数字孪生场景</span></div><ArrowRight /></RouterLink>
        <RouterLink to="/simulation"><div class="workflow-icon"><Activity /></div><div><b>疏散智能推演</b><span>动态路径规划与人群撤离模拟</span></div><ArrowRight /></RouterLink>
        <RouterLink to="/report"><div class="workflow-icon"><ShieldCheck /></div><div><b>演练评估报告</b><span>量化分析薄弱环节与优化建议</span></div><ArrowRight /></RouterLink>
      </div>
    </section>

    <div class="dash-main-grid">
      <div class="info-rail">
        <aside class="panel building-info" aria-label="教学楼信息">
          <div class="bi-head">
            <span class="bi-icon"><Building2 :size="19" /></span>
            <div class="bi-title"><b>信息工程教学楼</b><span><small>当前演示项目</small><em class="bi-badge">模型已就绪</em></span></div>
          </div>
          <div class="bi-stats">
            <div><span>建筑层数</span><b>3 层</b></div>
            <div><span>建筑面积</span><b>2,860 m²</b></div>
            <div><span>在楼人数</span><b>141 人</b></div>
            <div><span>消防设施</span><b>60 个</b></div>
          </div>
          <div class="bi-progress"><div><span>演示准备进度</span><b>100%</b></div><i><em></em></i></div>
        </aside>
        <div class="rail-metrics">
          <MetricCard compact label="在楼人数" value="141" unit="人" :icon="Users" />
          <MetricCard compact label="消防设备" value="59/60" unit="在线" :icon="Radio" tone="purple" />
          <MetricCard compact label="安全评分" value="92.6" unit="分" :icon="ShieldCheck" tone="green" />
          <MetricCard compact label="预计撤离" value="03:42" unit="min" :icon="Clock3" tone="orange" />
        </div>
      </div>

      <section class="panel overview-plan">
        <SectionTitle title="建筑实时态势" subtitle="教学楼 · 一层数字化平面图" tag="LIVE">
          <RouterLink to="/building" class="text-link">查看三维模型 <ArrowRight :size="14" /></RouterLink>
        </SectionTitle>
        <div class="plan-stage"><CadPlan /></div>
        <div class="plan-legend"><span><i class="smoke"></i>烟雾探测器</span><span><i class="hydrant"></i>消防栓</span><span><i class="exit"></i>安全出口</span><span><i class="people-dot"></i>人员密度</span></div>
      </section>

      <div class="side-stack">
        <section class="panel device-panel">
          <SectionTitle title="消防设施状态" subtitle="60 个设备节点" />
          <div ref="bubbleBox" class="device-bubbles">
            <div
              v-for="(device, i) in deviceRows" :key="device.type"
              class="device-bubble" :class="device.status" :style="bubbleStyle(i)" tabindex="0"
              :aria-label="`${device.type}，${device.percent}% 在线，${device.ok} / ${device.count}，${statusText(device.status)}，可拖动或使用方向键移动`"
              @pointerdown="startBubbleDrag($event, i)" @keydown="nudgeBubble($event, i)"
            >
              <i class="bub-shine" aria-hidden="true"></i>
              <i class="bub-shine2" aria-hidden="true"></i>
              <i class="bub-shine3" aria-hidden="true"></i>
              <b>{{ device.percent }}<small>%</small></b>
              <span class="bubble-name">{{ device.type }}</span>
              <span class="bubble-ratio">{{ device.ok }} / {{ device.count }} 在线</span>
              <span class="bubble-pill" :class="device.status">{{ statusText(device.status) }}</span>
            </div>
          </div>
        </section>
        <section class="panel ai-panel">
          <div class="ai-head"><div><Cpu :size="21" /><span>AI 风险研判</span></div><b>实时</b></div>
          <div class="ai-score">
            <div class="score-stage">
              <i class="score-wedge" aria-hidden="true"></i>
              <div class="score-gauge">
                <svg viewBox="0 0 120 120" aria-hidden="true">
                  <defs>
                    <linearGradient id="gaugeArc" x1="0" y1="0" x2="1" y2="1">
                      <stop class="arc-from" offset="0" />
                      <stop class="arc-to" offset="1" />
                    </linearGradient>
                  </defs>
                  <circle class="gauge-track" cx="60" cy="60" r="52" pathLength="100" />
                  <circle class="gauge-value" cx="60" cy="60" r="52" pathLength="100" />
                </svg>
              </div>
              <div class="score-tile">
                <strong>18<small>/100</small></strong>
                <span>综合风险指数</span>
              </div>
            </div>
            <div class="score-level"><b>低风险</b><span>LEVEL Ⅰ</span></div>
          </div>
          <div class="risk-item"><Activity :size="15" /><div><b>烟雾浓度</b><span>全部区域处于安全阈值</span></div><em>正常</em></div>
          <div class="risk-item"><MapPinned :size="15" /><div><b>疏散通道</b><span>西侧楼梯口轻微拥堵风险</span></div><em class="warn">关注</em></div>
        </section>
      </div>
    </div>
  </div>
</template>

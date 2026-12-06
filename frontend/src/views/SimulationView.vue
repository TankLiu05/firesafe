<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { AlertTriangle, BellRing, CheckCircle2, CircleStop, Clock3, Flame, Gauge, Pause, Play, RotateCcw, Route, Settings2, ShieldCheck, Siren, Users } from 'lucide-vue-next'
import CadPlan from '../components/CadPlan.vue'
import SectionTitle from '../components/SectionTitle.vue'

type RunState = 'ready' | 'running' | 'paused' | 'done'
const state = ref<RunState>('ready')
const progress = ref(0)
const speed = ref(1)
const fireRoom = ref('R104')
const intensity = ref('中等')
let timer = 0
const elapsed = computed(() => Math.round(progress.value * 222))
const timeText = computed(() => `${String(Math.floor(elapsed.value / 60)).padStart(2,'0')}:${String(elapsed.value % 60).padStart(2,'0')}`)
const evacuated = computed(() => Math.min(141, Math.floor(Math.pow(progress.value, .7) * 141)))
const danger = computed(() => Math.max(0, Math.round(9 - progress.value * 9)))
const congestion = computed(() => progress.value < .25 ? 2 : progress.value < .7 ? 1 : 0)

const start = () => {
  if (state.value === 'done') progress.value = 0
  state.value = 'running'; window.clearInterval(timer)
  timer = window.setInterval(() => {
    progress.value = Math.min(1, progress.value + .0035 * speed.value)
    if (progress.value >= 1) { state.value = 'done'; window.clearInterval(timer) }
  }, 35)
}
const pause = () => { state.value = 'paused'; window.clearInterval(timer) }
const reset = () => { state.value = 'ready'; progress.value = 0; window.clearInterval(timer) }
onBeforeUnmount(() => window.clearInterval(timer))
</script>

<template>
  <div class="page-content simulation-view">
    <div class="page-heading"><div><span class="eyebrow"><i></i>步骤 3 / 4</span><h2>火灾疏散智能推演</h2><p>设置火灾位置和强度，查看人员疏散路径、撤离进度与通道状态。</p></div><div class="step-chip">流程进度 <b>03</b><span>/ 04</span></div></div>
    <div class="simulation-grid">
      <aside class="config-column">
        <section class="panel sim-config">
          <SectionTitle title="火灾场景配置" subtitle="设置推演初始条件"><Settings2 :size="18" /></SectionTitle>
          <label>起火楼层<select><option>二层</option><option>一层</option><option>三层</option></select></label>
          <label>起火位置<select v-model="fireRoom"><option value="R104">网络设备间 R104</option><option value="R103">计算机实验室 R103</option><option value="R106">创新工作室 R106</option></select></label>
          <label>火灾强度<div class="segmented"><button v-for="item in ['较小','中等','猛烈']" :key="item" :class="{ active: intensity === item }" @click="intensity = item">{{ item }}</button></div></label>
          <label>人员总数<div class="range-value"><input type="range" min="80" max="200" value="141" /><b>141 人</b></div></label>
          <div class="scenario-tag"><Flame :size="18" /><div><b>电气设备短路起火</b><span>烟气蔓延模型 · 中等速率</span></div></div>
          <button v-if="state === 'ready' || state === 'done'" class="primary-button full" @click="start"><Play :size="17" fill="currentColor" />{{ state === 'done' ? '重新开始推演' : '启动智能推演' }}</button>
          <button v-else-if="state === 'running'" class="danger-button full" @click="pause"><Pause :size="17" fill="currentColor" />暂停推演</button>
          <button v-else class="primary-button full" @click="start"><Play :size="17" fill="currentColor" />继续推演</button>
        </section>
        <section class="panel algorithm-card"><div><Gauge :size="20" /><span><b>FirePath-A* 动态规划</b><small>综合距离、烟气、拥堵与通行能力</small></span></div><em>计算耗时 42ms</em></section>
      </aside>

      <section class="panel simulation-stage">
        <div class="simulation-head"><div><h2>实时疏散态势</h2><span><i :class="state"></i>{{ state === 'running' ? '推演运行中' : state === 'paused' ? '推演已暂停' : state === 'done' ? '推演已完成' : '等待启动' }}</span></div><div class="sim-clock"><Clock3 :size="17" /><span>推演时间<b>{{ timeText }}</b></span></div></div>
        <div class="sim-map"><CadPlan show-route :active-room="fireRoom" :people-progress="progress" /><div v-if="state === 'ready'" class="ready-overlay"><div><Siren :size="31" /><b>场景配置完成</b><span>点击“启动智能推演”开始演示</span></div></div><div v-if="state === 'done'" class="done-badge"><CheckCircle2 :size="18" />全部人员已安全撤离</div></div>
        <div class="sim-controls"><button :aria-label="state === 'running' ? '暂停推演' : '继续推演'" @click="state === 'running' ? pause() : start()"><Pause v-if="state === 'running'" :size="16" /><Play v-else :size="16" /></button><button aria-label="重置推演" @click="reset"><RotateCcw :size="16" /></button><div class="timeline-track" role="progressbar" aria-label="疏散推演进度" aria-valuemin="0" aria-valuemax="100" :aria-valuenow="Math.round(progress * 100)"><i :style="{ width: `${progress * 100}%` }"></i><span :style="{ left: `${progress * 100}%` }"></span></div><select v-model="speed" aria-label="推演播放速度"><option :value=".5">0.5×</option><option :value="1">1.0×</option><option :value="2">2.0×</option><option :value="4">4.0×</option></select></div>
      </section>

      <aside class="status-column">
        <div class="sim-metrics">
          <div><span><Users :size="17" />已撤离</span><b>{{ evacuated }}<small>/141 人</small></b><i><em :style="{ width: `${evacuated / 141 * 100}%` }"></em></i></div>
          <div><span><AlertTriangle :size="17" />危险区域</span><b>{{ danger }}<small>人</small></b><i class="red"><em :style="{ width: `${danger / 9 * 100}%` }"></em></i></div>
          <div><span><Route :size="17" />通道拥堵</span><b>{{ congestion }}<small>处</small></b><i class="orange"><em :style="{ width: `${congestion / 2 * 100}%` }"></em></i></div>
        </div>
        <section class="panel event-stream"><SectionTitle title="AI 推演事件流" tag="LIVE" /><div class="event-list"><div :class="{ current: progress < .1, passed: progress >= .1 }"><i><BellRing /></i><span><b>火情确认与警报触发</b><small>00:08 · 置信度 96.8%</small></span></div><div :class="{ current: progress >= .1 && progress < .35, passed: progress >= .35 }"><i><Route /></i><span><b>动态路径规划完成</b><small>00:12 · 生成 3 条分流路线</small></span></div><div :class="{ current: progress >= .35 && progress < .7, passed: progress >= .7 }"><i><Users /></i><span><b>人员分流疏散</b><small>01:26 · 东西出口负载均衡</small></span></div><div :class="{ current: progress >= .7 && progress < 1, passed: progress >= 1 }"><i><ShieldCheck /></i><span><b>完成全员撤离</b><small>03:42 · 141 人安全抵达</small></span></div></div></section>
        <RouterLink v-if="state === 'done'" to="/report" class="primary-button full report-entry">查看评估报告 <ShieldCheck :size="17" /></RouterLink>
      </aside>
    </div>
  </div>
</template>

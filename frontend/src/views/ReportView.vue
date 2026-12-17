<script setup lang="ts">
import { computed } from 'vue'
import { ArrowDownToLine, ArrowRight, Award, CheckCircle2, Clock3, Flame, Gauge, Printer, ShieldCheck, Users } from 'lucide-vue-next'
import SectionTitle from '../components/SectionTitle.vue'
import StepNav from '../components/StepNav.vue'
import { latestSimulationBuildingName, latestSimulationMode, latestSimulationResult, latestSimulationTimestamp } from '../stores/simulation-result'

const sim = computed(() => latestSimulationResult.value)
const totalPeople = computed(() => sim.value?.totalPeople ?? 0)
const evacuatedPeople = computed(() => sim.value?.evacuatedTotal ?? 0)
const evacRate = computed(() => sim.value?.evacuationRate ?? 0)
const durationText = computed(() => {
  if (!sim.value) return '--:--'
  const s = Math.round(sim.value.durationSeconds)
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
})
const scoreText = computed(() => (sim.value ? sim.value.score.toFixed(1) : '0.0'))
const gradeText = computed(() => {
  const s = Number(scoreText.value)
  return s >= 90 ? '优秀' : s >= 75 ? '良好' : '需改进'
})

const curvePoints = computed(() => {
  if (!sim.value?.frames.length) return ''
  const frames = sim.value.frames
  const total = Math.max(1, sim.value.totalPeople)
  return frames
    .map((f, idx) => {
      const x = (idx / Math.max(1, frames.length - 1)) * 600
      const y = 200 - (f.evacuatedCount / total) * 180
      return `${x.toFixed(1)},${y.toFixed(1)}`
    })
    .join(' ')
})

const curveAreaPoints = computed(() => (curvePoints.value ? `0,200 ${curvePoints.value} 600,200` : ''))

// Compute dynamic 6-axis evaluation points from real simulation metrics
const radarPoints = computed(() => {
  const s = sim.value
  if (!s) return []
  const evacRatio = Math.min(1, s.evacuationRate / 100)
  const timeScore = Math.max(0.35, Math.min(1, 1 - Math.max(0, s.durationSeconds - 20) / 140))
  const activeExits = s.exitBreakdown.filter((e) => !e.blocked && e.count > 0).length
  const balanceScore = activeExits >= 2 ? 0.92 : activeExits === 1 ? 0.72 : 0.45
  const riskScore = Math.max(0.3, Math.min(1, 1 - s.trappedTotal / Math.max(1, s.totalPeople)))
  const fireCtrl = Math.max(0.4, Math.min(1, 1 - s.peakHrrKw / 10000))
  const scores = [
    Math.max(0.4, timeScore),         // 响应速度
    balanceScore,                     // 路径合理
    Math.min(1, 0.55 + activeExits * 0.2), // 设施效能
    evacRatio,                        // 撤离效率
    Math.max(0.4, s.score / 100),     // 组织协调
    riskScore * 0.6 + fireCtrl * 0.4, // 风险控制
  ]
  const angles = [-90, -30, 30, 90, 150, 210].map((deg) => (deg * Math.PI) / 180)
  return scores.map((val, idx) => ({
    x: Number((Math.cos(angles[idx]) * (val * 94)).toFixed(1)),
    y: Number((Math.sin(angles[idx]) * (val * 94)).toFixed(1)),
  }))
})

const radarPolygonAttr = computed(() => radarPoints.value.map((p) => `${p.x},${p.y}`).join(' '))

const exitRows = computed(() => {
  if (!sim.value?.exitBreakdown.length) return []
  const total = Math.max(1, sim.value.totalPeople)
  return sim.value.exitBreakdown.map((item) => ({
    zone: `${item.id}（${item.kind === 'breakable_window' ? '应急破窗' : item.kind === 'stair_exit' ? '楼梯出口' : '建筑安全出口'}）`,
    people: item.count,
    time: durationText.value,
    distance: `${((item.count / total) * 100).toFixed(0)}% 分流`,
    exit: item.id,
    status: item.blocked ? '烟火封堵' : item.count > total * 0.65 ? '高负荷' : '正常分流',
  }))
})

const dynamicSuggestions = computed(() => {
  const s = sim.value
  if (!s) return []
  const tips = []
  if (s.trappedTotal > 0) {
    tips.push({
      id: '01',
      title: `消除 ${s.trappedTotal} 人滞留风险`,
      body: `本次在「${s.fireOrigin.roomLabel}」发生 ${s.intensity} 火情，部分通道被烟火封堵导致未全员撤离，建议开启合标外墙窗的破窗逃生权限或优化通道分流。`,
      badge: `安全率 ${s.evacuationRate}%`,
    })
  } else {
    tips.push({
      id: '01',
      title: '全员在可控时间内安全撤离',
      body: `「${s.fireOrigin.roomLabel}」起火后 ${s.totalPeople} 人在 ${s.durationSeconds.toFixed(1)} 秒内全部通过有效出口撤离，势场自动分流有效。`,
      badge: `用时 ${s.durationSeconds.toFixed(1)} 秒`,
    })
  }
  const usedWindow = s.exitBreakdown.find((e) => e.kind === 'breakable_window' && e.count > 0)
  tips.push(
    usedWindow
      ? {
          id: '02',
          title: `已启用应急破窗 ${usedWindow.id}`,
          body: `常规门受烟火阻断期间有 ${usedWindow.count} 人经 ${usedWindow.id} 完成破窗撤离，建议在对应房间配备破窗锤与缓降器材。`,
          badge: '应急冗余生效',
        }
      : {
          id: '02',
          title: '火势与烟气蔓延控制建议',
          body: `本次峰值热释放率达 ${Math.round(s.peakHrrKw)} kW，建议在走廊转角及核心起火区加强自动喷淋与排烟口联动。`,
          badge: `峰值 ${Math.round(s.peakHrrKw)} kW`,
        },
  )
  tips.push({
    id: '03',
    title: '重点核对楼梯与电梯物理隔离',
    body: '系统已在寻路中将全部电梯井道设为禁行红区；演练时应确保前室常闭防火门与防烟楼梯间标识清晰。',
    badge: `计算耗时 ${s.computeMs} ms`,
  })
  return tips
})

const printReport = () => window.print()
</script>

<template>
  <div class="page-content report-view">
    <div class="page-heading report-heading">
      <div>
        <StepNav />
        <h2>消防演练评估报告</h2>
        <p>
          {{ sim ? `建筑「${latestSimulationBuildingName}」${latestSimulationMode === '3d' ? '三维' : '二维'}实景推演结论（生成于 ${latestSimulationTimestamp}）` : '尚未完成火灾疏散推演，请先运行三维模拟演练或二维推演生成真实评估数据。' }}
        </p>
      </div>
      <div v-if="sim" class="report-actions">
        <button type="button" @click="printReport"><Printer :size="16" />打印</button>
        <button type="button" class="primary-button" @click="printReport"><ArrowDownToLine :size="16" />导出 PDF</button>
      </div>
    </div>

    <section v-if="!sim" class="panel report-empty">
      <Flame :size="36" />
      <b>暂无可生成的演练评估报告</b>
      <p>系统已移除演示假数据。请先在「智能疏散推演」页面选定起火点、设置人员并运行一次 2D 火灾疏散模拟，系统将自动在此汇总真实评估报告。</p>
      <RouterLink to="/simulation" class="primary-button">前往 2D 疏散推演 <ArrowRight :size="16" /></RouterLink>
    </section>

    <template v-else>
      <section class="report-cover panel">
        <div class="report-id">REAL-SIM · {{ sim.intensity }}火势</div>
        <div class="score-ring"><div><strong>{{ scoreText }}</strong><span>综合评分</span></div></div>
        <div class="report-summary">
          <span>FIRE ORIGIN: {{ sim.fireOrigin.roomLabel }}</span>
          <h2>本次消防演练综合评定：<b>{{ gradeText }}</b></h2>
          <p>
            共 {{ totalPeople }} 名人员参与演练，成功安全撤离 {{ evacuatedPeople }} 人（安全撤离率 {{ evacRate }}%），总撤离用时 {{ durationText }}，火势峰值热释放率 {{ Math.round(sim.peakHrrKw) }} kW。
          </p>
          <div>
            <span><CheckCircle2 :size="15" />安全撤离率 {{ evacRate }}%</span>
            <span><CheckCircle2 :size="15" />起火区域：{{ sim.fireOrigin.roomLabel }}</span>
            <span><CheckCircle2 :size="15" />禁乘电梯规则已生效</span>
          </div>
        </div>
        <Award class="cover-award" :size="96" />
      </section>

      <div class="report-metrics">
        <div><span><Users /></span><div><small>参与演练人数</small><b>{{ totalPeople }}<em>人</em></b><p>成功撤离 {{ evacuatedPeople }} 人</p></div></div>
        <div><span><Clock3 /></span><div><small>总撤离用时</small><b>{{ durationText }}</b><p>共 {{ sim.frames.length }} 个时间步</p></div></div>
        <div><span><Gauge /></span><div><small>火势峰值功率</small><b>{{ Math.round(sim.peakHrrKw) }}<em>kW</em></b><p>{{ sim.intensity }} t² 成长模型</p></div></div>
        <div><span><ShieldCheck /></span><div><small>安全撤离率</small><b>{{ evacRate }}<em>%</em></b><p>{{ sim.trappedTotal ? `滞留 ${sim.trappedTotal} 人` : '无人员滞留' }}</p></div></div>
      </div>

      <div class="report-analysis-grid">
        <section class="panel evacuation-curve">
          <SectionTitle title="人员疏散进程" subtitle="累计撤离人数 / 推演时间" tag="EVACUATION CURVE" />
          <div class="chart-area">
            <div class="chart-y"><span>{{ totalPeople }}</span><span>{{ Math.round(totalPeople * 0.75) }}</span><span>{{ Math.round(totalPeople * 0.5) }}</span><span>{{ Math.round(totalPeople * 0.25) }}</span><span>0</span></div>
            <svg viewBox="0 0 600 220" preserveAspectRatio="none">
              <defs>
                <linearGradient id="area" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0" stop-color="#28cfff" stop-opacity=".35" />
                  <stop offset="1" stop-color="#28cfff" stop-opacity="0" />
                </linearGradient>
              </defs>
              <path class="grid-lines" d="M0 20H600M0 56H600M0 92H600M0 128H600M0 164H600M0 200H600" />
              <polygon v-if="curveAreaPoints" fill="url(#area)" :points="curveAreaPoints" />
              <polyline v-if="curvePoints" fill="none" stroke="#0284c7" stroke-width="2.5" :points="curvePoints" />
            </svg>
            <div class="chart-x"><span>00:00</span><span>中期推进</span><span>{{ durationText }}</span></div>
            <div class="chart-callout"><b>{{ evacuatedPeople }} 人</b><span>{{ durationText }} 结束</span></div>
          </div>
        </section>

        <section class="panel ability-radar">
          <SectionTitle title="能力维度评估" subtitle="基于真实演练指标计算" />
          <div class="radar-chart">
            <svg viewBox="0 0 300 260">
              <g transform="translate(150 130)">
                <path v-for="n in 4" :key="n" :d="`M0,${-25*n} L${21.65*n},${-12.5*n} L${21.65*n},${12.5*n} L0,${25*n} L${-21.65*n},${12.5*n} L${-21.65*n},${-12.5*n}Z`" />
                <polygon v-if="radarPolygonAttr" class="radar-value" :points="radarPolygonAttr" />
                <circle v-for="(pt, idx) in radarPoints" :key="idx" :cx="pt.x" :cy="pt.y" r="3" />
              </g>
            </svg>
            <span class="r1">响应速度</span><span class="r2">路径合理</span><span class="r3">设施效能</span><span class="r4">撤离效率</span><span class="r5">组织协调</span><span class="r6">风险控制</span>
          </div>
        </section>
      </div>

      <section class="panel zone-table">
        <SectionTitle title="出口与应急窗分流统计" subtitle="各疏散口实际承载人数与占比" :tag="`${exitRows.length} 个通道`" />
        <div class="table-wrap">
          <table>
            <thead><tr><th>出口 / 区域</th><th>撤离人数</th><th>耗时</th><th>分流负荷</th><th>出口编号</th><th>状态评价</th></tr></thead>
            <tbody>
              <tr v-for="row in exitRows" :key="row.zone">
                <td><b>{{ row.zone }}</b></td>
                <td>{{ row.people }} 人</td>
                <td>{{ row.time }}</td>
                <td>{{ row.distance }}</td>
                <td>{{ row.exit }}</td>
                <td><span :class="row.status.includes('堵') || row.status.includes('高') ? 'status-warn' : 'status-good'">{{ row.status }}</span></td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="panel ai-suggestions">
        <SectionTitle title="AI 演练诊断建议" subtitle="基于本次 2D 火势与路径阻塞情况生成" :tag="`${dynamicSuggestions.length} 项建议`" />
        <div class="suggestion-list">
          <div v-for="tip in dynamicSuggestions" :key="tip.id">
            <span>{{ tip.id }}</span>
            <div><b>{{ tip.title }}</b><p>{{ tip.body }}</p><em>{{ tip.badge }}</em></div>
          </div>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.report-empty { min-height: 360px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px; padding: 36px 24px; color: #64748b; text-align: center; }
.report-empty svg { color: #ef4444; }
.report-empty b { color: #0f172a; font-size: 15px; }
.report-empty p { margin: 0; max-width: 480px; font-size: 12px; line-height: 1.7; }
</style>

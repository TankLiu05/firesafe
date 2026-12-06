<script setup lang="ts">
import { ArrowDownToLine, Award, CheckCircle2, Clock3, FileCheck2, Gauge, Lightbulb, Printer, ShieldCheck, TrendingUp, Users } from 'lucide-vue-next'
import SectionTitle from '../components/SectionTitle.vue'
import { reportRows } from '../data/demo'
const printReport = () => window.print()
</script>
<template>
  <div class="page-content report-view">
    <div class="page-heading report-heading"><div><span class="eyebrow"><i></i>步骤 4 / 4</span><h2>消防演练评估报告</h2><p>汇总撤离时间、人员状态和区域效率，给出本次演练结论与改进建议。</p></div><div class="report-actions"><button @click="printReport"><Printer :size="16" />打印</button><button class="primary-button" @click="printReport"><ArrowDownToLine :size="16" />导出 PDF</button></div></div>
    <section class="report-cover panel">
      <div class="report-id">REPORT NO. FS-20261206-001</div><div class="score-ring"><div><strong>92.6</strong><span>综合评分</span></div></div>
      <div class="report-summary"><span>EXCELLENT PERFORMANCE</span><h2>本次消防演练综合评定：<b>优秀</b></h2><p>全部 141 人在 3 分 42 秒内完成安全撤离，未发生人员滞留。AI 动态分流有效缓解主要出口拥堵，总体达到预期演练目标。</p><div><span><CheckCircle2 :size="15" />安全撤离率 100%</span><span><CheckCircle2 :size="15" />响应时间达标</span><span><CheckCircle2 :size="15" />路径规划有效</span></div></div>
      <Award class="cover-award" :size="96" />
    </section>
    <div class="report-metrics">
      <div><span><Users /></span><div><small>参与演练人数</small><b>141<em>人</em></b><p>全部安全撤离</p></div></div>
      <div><span><Clock3 /></span><div><small>总撤离用时</small><b>03:42</b><p>优于目标 1分18秒</p></div></div>
      <div><span><Gauge /></span><div><small>平均响应时间</small><b>8.6<em>秒</em></b><p>报警响应迅速</p></div></div>
      <div><span><ShieldCheck /></span><div><small>安全撤离率</small><b>100<em>%</em></b><p>无人员滞留</p></div></div>
    </div>
    <div class="report-analysis-grid">
      <section class="panel evacuation-curve"><SectionTitle title="人员疏散进程" subtitle="累计撤离人数 / 推演时间" tag="EVACUATION CURVE" /><div class="chart-area"><div class="chart-y"><span>150</span><span>120</span><span>90</span><span>60</span><span>30</span><span>0</span></div><svg viewBox="0 0 600 220" preserveAspectRatio="none"><defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#28cfff" stop-opacity=".35"/><stop offset="1" stop-color="#28cfff" stop-opacity="0"/></linearGradient></defs><path class="grid-lines" d="M0 20H600M0 56H600M0 92H600M0 128H600M0 164H600M0 200H600"/><path class="curve-area" d="M0 200 C55 198 75 175 110 160 S175 115 220 102 S300 75 350 63 S430 36 490 29 S560 21 600 20 L600 200Z"/><path class="curve-line" d="M0 200 C55 198 75 175 110 160 S175 115 220 102 S300 75 350 63 S430 36 490 29 S560 21 600 20"/></svg><div class="chart-x"><span>00:00</span><span>00:45</span><span>01:30</span><span>02:15</span><span>03:00</span><span>03:42</span></div><div class="chart-callout"><b>141 人</b><span>03:42 完成撤离</span></div></div></section>
      <section class="panel ability-radar"><SectionTitle title="能力维度评估" subtitle="六维指标综合分析" /><div class="radar-chart"><svg viewBox="0 0 300 260"><g transform="translate(150 130)"><path v-for="n in 4" :key="n" :d="`M0,${-25*n} L${21.65*n},${-12.5*n} L${21.65*n},${12.5*n} L0,${25*n} L${-21.65*n},${12.5*n} L${-21.65*n},${-12.5*n}Z`"/><path class="radar-value" d="M0,-94 L78,-45 L78,45 L0,88 L-72,42 L-82,-47Z"/><circle cx="0" cy="-94" r="3"/><circle cx="78" cy="-45" r="3"/><circle cx="78" cy="45" r="3"/><circle cx="0" cy="88" r="3"/><circle cx="-72" cy="42" r="3"/><circle cx="-82" cy="-47" r="3"/></g></svg><span class="r1">响应速度</span><span class="r2">路径合理</span><span class="r3">设施效能</span><span class="r4">撤离效率</span><span class="r5">组织协调</span><span class="r6">风险控制</span></div></section>
    </div>
    <section class="panel zone-table"><SectionTitle title="分区疏散效能" subtitle="各区域人员疏散过程数据对比" tag="4 个分析区域" /><div class="table-wrap"><table><thead><tr><th>区域</th><th>疏散人数</th><th>撤离用时</th><th>平均距离</th><th>主要出口</th><th>效能评价</th></tr></thead><tbody><tr v-for="row in reportRows" :key="row.zone"><td><b>{{ row.zone }}</b></td><td>{{ row.people }} 人</td><td>{{ row.time }}</td><td>{{ row.distance }}</td><td>{{ row.exit }}</td><td><span :class="row.status === '待优化' ? 'status-warn' : 'status-good'">{{ row.status }}</span></td></tr></tbody></table></div></section>
    <section class="panel ai-suggestions"><SectionTitle title="AI 优化建议" subtitle="根据本次推演薄弱环节自动生成" tag="3 项建议" /><div class="suggestion-list"><div><span>01</span><div><b>优化二层西区疏散分流策略</b><p>该区域在 01:35—02:10 出现短时拥堵，建议将 30% 人员提前引导至东侧楼梯，可缩短预计撤离时间约 18 秒。</p><em>预期提升 +8.2%</em></div></div><div><span>02</span><div><b>补充网络设备间独立烟感节点</b><p>当前烟雾探测平均响应为 8.6 秒，在机柜顶部增设一个高灵敏度探测器，可将火情确认时间缩短至 5 秒以内。</p><em>预期提升 +4.6%</em></div></div><div><span>03</span><div><b>加强西侧出口引导标识</b><p>模拟中有 7 人在首个路径决策点短暂停留，建议增加动态发光疏散标识并开展针对性引导演练。</p><em>风险降低 -12%</em></div></div></div></section>
    <div class="report-sign"><FileCheck2 :size="20" /><span>报告由 FireSafe AI 评估引擎自动生成 · 生成时间 2026-12-06 14:32:18</span><b>数据完整性校验通过</b></div>
  </div>
</template>

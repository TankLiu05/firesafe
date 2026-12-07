<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { Activity, AlertTriangle, ArrowRight, Building2, CheckCircle2, Clock3, Cpu, MapPinned, Radio, ShieldAlert, ShieldCheck, Users } from 'lucide-vue-next'
import CadPlan from '../components/CadPlan.vue'
import MetricCard from '../components/MetricCard.vue'
import SectionTitle from '../components/SectionTitle.vue'
import { devices } from '../data/demo'

const deviceRows = devices.map((device) => {
  const ratio = device.ok / device.count
  const status = ratio === 1 ? 'ok' : ratio >= 0.5 ? 'warn' : 'danger'
  return { ...device, status }
})

const now = ref(new Date())
let timer = 0
onMounted(() => { timer = window.setInterval(() => { now.value = new Date() }, 1000) })
onBeforeUnmount(() => window.clearInterval(timer))
</script>

<template>
  <div class="dashboard page-content">
    <section class="hero-banner">
      <div class="hero-blobs" aria-hidden="true"><i></i><i></i><i></i></div>
      <div class="hero-copy">
        <div class="eyebrow"><span></span>FireSafe 消防逃生智能推演系统</div>
        <h2>教学楼消防疏散<br /><span>数字化推演与评估</span></h2>
        <div class="hero-actions">
          <RouterLink to="/blueprint" class="primary-button">开始全流程推演 <ArrowRight :size="17" /></RouterLink>
        </div>
      </div>
      <div class="hero-time"><b>{{ now.toLocaleTimeString('zh-CN', { hour12: false }) }}</b><span>{{ now.toLocaleDateString('zh-CN') }} · 实时态势</span></div>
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
          <MetricCard compact label="在楼人数" value="141" unit="人" trend="当前人员分布正常" :icon="Users" />
          <MetricCard compact label="消防设备" value="59/60" unit="在线" trend="设备在线率 98.3%" :icon="Radio" tone="purple" />
          <MetricCard compact label="安全评分" value="92.6" unit="分" trend="较上次演练提升 3.2%" :icon="ShieldCheck" tone="green" />
          <MetricCard compact label="预计撤离" value="03:42" unit="min" trend="满足 5 分钟安全目标" :icon="Clock3" tone="orange" />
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
          <div v-for="(device, i) in deviceRows" :key="device.type" class="device-row" :class="`is-${device.status}`">
            <div class="device-ring" :style="{ '--ring': device.color, '--percent': `${device.ok / device.count * 360}deg`, animationDelay: `${120 + i * 100}ms` }"><span>{{ device.ok }}</span></div>
            <div class="device-info"><b>{{ device.type }}</b><span>{{ device.ok }} / {{ device.count }} 在线</span></div>
            <CheckCircle2 v-if="device.status === 'ok'" :size="17" color="#2be0a5" />
            <AlertTriangle v-else-if="device.status === 'warn'" :size="17" color="#ffb84d" />
            <ShieldAlert v-else :size="17" color="#ef4444" />
          </div>
        </section>
        <section class="panel ai-panel">
          <div class="ai-head"><div><Cpu :size="21" /><span>AI 风险研判</span></div><b>实时</b></div>
          <div class="ai-score"><div class="score-gauge"><strong>低风险</strong><span>LEVEL Ⅰ</span></div><div><b>综合风险指数</b><strong>18<small>/100</small></strong></div></div>
          <div class="risk-item"><Activity :size="15" /><div><b>烟雾浓度</b><span>全部区域处于安全阈值</span></div><em>正常</em></div>
          <div class="risk-item"><MapPinned :size="15" /><div><b>疏散通道</b><span>西侧楼梯口轻微拥堵风险</span></div><em class="warn">关注</em></div>
        </section>
      </div>
    </div>

    <section class="workflow panel">
      <SectionTitle title="智能推演工作流" subtitle="四步完成一次数字化消防演练" />
      <div class="workflow-steps">
        <RouterLink to="/blueprint"><i>01</i><div class="workflow-icon"><MapPinned /></div><div><b>AI 图纸解析</b><span>智能识别建筑空间与消防设施</span></div><ArrowRight /></RouterLink>
        <RouterLink to="/building"><i>02</i><div class="workflow-icon"><Building2 /></div><div><b>三维模型生成</b><span>一键构建可交互数字孪生场景</span></div><ArrowRight /></RouterLink>
        <RouterLink to="/simulation"><i>03</i><div class="workflow-icon"><Activity /></div><div><b>疏散智能推演</b><span>动态路径规划与人群撤离模拟</span></div><ArrowRight /></RouterLink>
        <RouterLink to="/report"><i>04</i><div class="workflow-icon"><ShieldCheck /></div><div><b>演练评估报告</b><span>量化分析薄弱环节与优化建议</span></div><ArrowRight /></RouterLink>
      </div>
    </section>
  </div>
</template>

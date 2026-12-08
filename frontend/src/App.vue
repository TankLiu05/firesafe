<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import {
  Bell, Building2, ChevronRight, FileChartColumn, Flame, LayoutDashboard,
  Map, Menu, RadioTower, ScanLine, ShieldCheck, Sparkles, UserRound, X,
} from 'lucide-vue-next'

const route = useRoute()
const collapsed = ref(false)
const mobileOpen = ref(false)
const currentTitle = computed(() => String(route.meta.title ?? '系统总览'))
const nav = [
  { path: '/', label: '系统总览', icon: LayoutDashboard, no: '01' },
  { path: '/blueprint', label: 'AI 图纸解析', icon: Map, no: '02' },
  { path: '/plan', label: '二维平面图', icon: ScanLine, no: '03' },
  { path: '/building', label: '三维建筑生成', icon: Building2, no: '04' },
  { path: '/simulation', label: '智能疏散推演', icon: RadioTower, no: '05' },
  { path: '/report', label: '演练评估报告', icon: FileChartColumn, no: '06' },
]
</script>

<template>
  <div class="app-shell" :class="{ 'is-collapsed': collapsed, 'mobile-nav-open': mobileOpen }">
    <a class="skip-link" href="#main-content">跳到主要内容</a>
    <aside class="sidebar">
      <div class="brand">
        <div class="brand-mark"><Flame :size="24" fill="currentColor" /></div>
        <div class="brand-copy">
          <strong>Fire<span>Safe</span></strong>
          <small>AI消防逃生智能推演系统</small>
        </div>
        <button class="mobile-close" aria-label="关闭导航菜单" @click="mobileOpen = false"><X :size="20" /></button>
      </div>

      <div class="nav-caption">推演工作台</div>
      <nav>
        <RouterLink v-for="item in nav" :key="item.path" :to="item.path" @click="mobileOpen = false">
          <span class="nav-no">{{ item.no }}</span>
          <component :is="item.icon" :size="19" />
          <span class="nav-label">{{ item.label }}</span>
          <ChevronRight class="nav-arrow" :size="15" />
        </RouterLink>
      </nav>

      <div class="system-health">
        <div class="health-orbit"><ShieldCheck :size="25" /></div>
        <div><b>系统运行正常</b><span><i></i>AI 服务已就绪</span></div>
      </div>
      <button class="collapse-btn" :aria-label="collapsed ? '展开导航' : '收起导航'" @click="collapsed = !collapsed"><Menu :size="17" /><span>{{ collapsed ? '展开导航' : '收起导航' }}</span></button>
    </aside>
    <div class="mobile-mask" @click="mobileOpen = false"></div>

    <main id="main-content" class="main-area" tabindex="-1">
      <header class="topbar">
        <div class="topbar-left">
          <button class="mobile-menu" aria-label="打开导航菜单" @click="mobileOpen = true"><Menu :size="20" /></button>
          <div>
            <div class="breadcrumb">FireSafe <ChevronRight :size="13" /> {{ currentTitle }}</div>
            <h1>{{ currentTitle }}</h1>
          </div>
        </div>
        <div class="topbar-actions">
          <div class="ai-status"><Sparkles :size="15" /><span>AI Engine</span><b>ONLINE</b></div>
          <button class="icon-button" aria-label="查看系统通知"><Bell :size="18" /><i></i></button>
          <div class="operator"><div class="avatar"><UserRound :size="17" /></div><div><b>演示管理员</b><span>超级管理员</span></div></div>
        </div>
      </header>
      <div class="page-wrap">
        <RouterView v-slot="{ Component }">
          <Transition name="page" mode="out-in"><component :is="Component" /></Transition>
        </RouterView>
      </div>
      <footer><span>FireSafe Digital Twin Platform v1.0.0</span><span>教学演示环境 · 数据均为模拟生成</span></footer>
    </main>
  </div>
</template>

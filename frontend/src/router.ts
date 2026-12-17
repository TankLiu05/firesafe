import { createRouter, createWebHistory } from 'vue-router'
import DashboardView from './views/DashboardView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: DashboardView, meta: { title: '系统总览', step: 0 } },
    { path: '/blueprint', component: () => import('./views/BlueprintView.vue'), meta: { title: 'AI 图纸解析', step: 1 } },
    { path: '/plan', component: () => import('./views/PlanView.vue'), meta: { title: '二维平面图', step: 2 } },
    { path: '/building', component: () => import('./views/BuildingView.vue'), meta: { title: '三维建筑生成', step: 3 } },
    { path: '/simulation-3d', component: () => import('./views/Simulation3DView.vue'), meta: { title: '三维模拟演练', step: 4 } },
    { path: '/simulation', component: () => import('./views/SimulationView.vue'), meta: { title: '二维疏散推演', step: 5 } },
    { path: '/report', component: () => import('./views/ReportView.vue'), meta: { title: '演练评估报告', step: 6 } },
  ],
})

router.afterEach((to) => {
  document.title = `${String(to.meta.title)} · FireSafe`
  window.requestAnimationFrame(() => {
    document.getElementById('main-content')?.focus({ preventScroll: true })
  })
})

export default router

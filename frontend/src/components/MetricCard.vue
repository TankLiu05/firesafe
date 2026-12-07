<script setup lang="ts">
import type { Component } from 'vue'
defineProps<{ label: string; value: string; unit?: string; trend?: string; icon: Component; tone?: string; compact?: boolean }>()
</script>
<template>
  <div class="metric-card" :class="[`tone-${tone || 'cyan'}`, { compact }]">
    <div class="metric-top"><span>{{ label }}</span><div class="metric-icon"><component :is="icon" :size="20" /></div></div>
    <div class="metric-value">{{ value }} <small>{{ unit }}</small></div>
    <div class="metric-foot"><i></i>{{ trend }}</div>
    <div class="corner-line"></div>
  </div>
</template>

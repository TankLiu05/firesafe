<script setup lang="ts">
import type { Component } from 'vue'
defineProps<{ label: string; value: string; unit?: string; icon: Component; tone?: string; compact?: boolean }>()
</script>
<template>
  <div class="metric-card" :class="[`tone-${tone || 'cyan'}`, { compact }]">
    <div class="metric-icon"><component :is="icon" :size="20" /></div>
    <div class="metric-body">
      <span class="metric-label">{{ label }}</span>
      <div class="metric-value">{{ value }} <small>{{ unit }}</small></div>
    </div>
  </div>
</template>

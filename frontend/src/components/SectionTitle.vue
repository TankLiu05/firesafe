<script setup lang="ts">defineProps<{ title: string; subtitle?: string; tag?: string }>()</script>
<template><div class="section-title"><div><h2>{{ title }}</h2><p v-if="subtitle">{{ subtitle }}</p></div><span v-if="tag">{{ tag }}</span><slot /></div></template>

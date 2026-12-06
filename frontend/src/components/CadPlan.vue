<script setup lang="ts">
import { computed } from 'vue'
import { rooms } from '../data/demo'

const props = withDefaults(defineProps<{
  showLabels?: boolean
  showDevices?: boolean
  activeRoom?: string
  showRoute?: boolean
  peopleProgress?: number
}>(), { showLabels: true, showDevices: true, activeRoom: '', showRoute: false, peopleProgress: 0 })

const people = [
  [335, 268], [355, 275], [378, 255], [395, 282], [420, 263], [556, 267], [580, 285],
  [606, 255], [633, 280], [105, 255], [132, 275], [157, 250], [100, 95], [145, 125],
]
const movedPeople = computed(() => people.map((p, index) => {
  const phase = Math.max(0, Math.min(1, props.peopleProgress * 1.35 - index * 0.035))
  const target = index % 2 === 0 ? [735, 350] : [10, 350]
  return [p[0] + (target[0] - p[0]) * phase, p[1] + (target[1] - p[1]) * phase]
}))
</script>

<template>
  <svg class="cad-plan" viewBox="0 0 750 390" role="img" aria-label="教学楼一层CAD平面图">
    <defs>
      <pattern id="smallGrid" width="10" height="10" patternUnits="userSpaceOnUse">
        <path d="M 10 0 L 0 0 0 10" fill="none" stroke="#17365b" stroke-width="0.35" />
      </pattern>
      <pattern id="grid" width="50" height="50" patternUnits="userSpaceOnUse">
        <rect width="50" height="50" fill="url(#smallGrid)" /><path d="M 50 0 L 0 0 0 50" fill="none" stroke="#285179" stroke-width="0.6" />
      </pattern>
      <filter id="glow"><feGaussianBlur stdDeviation="3" result="b" /><feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge></filter>
      <marker id="arrow" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto"><path d="M0,0 L0,6 L7,3 z" fill="#27e8b4" /></marker>
    </defs>
    <rect width="750" height="390" fill="#071a33" /><rect width="750" height="390" fill="url(#grid)" opacity=".7" />

    <g class="walls">
      <path d="M20 30H705V345H20Z" fill="#0a203c" fill-opacity=".45" stroke="#66d9ff" stroke-width="5" />
      <path d="M220 30V345M480 30V345M20 185H705" fill="none" stroke="#51bde3" stroke-width="4" />
      <path d="M200 105H220M200 265H220M455 105H480M455 265H480M690 105H705M690 265H705" stroke="#071a33" stroke-width="10" />
      <path d="M200 105q20 0 20 20M200 265q20 0 20 20M455 105q25 0 25 25M455 265q25 0 25 25M690 105q15 0 15 15M690 265q15 0 15 15" fill="none" stroke="#58d3ff" stroke-width="1.5" />
      <path d="M220 172H480M220 198H480" stroke="#51bde3" stroke-width="1" stroke-dasharray="4 3" />
      <path d="M10 345v-30M715 345v-30" stroke="#2be0a5" stroke-width="8" />
    </g>

    <g v-for="room in rooms" :key="room.id" class="room-area" :class="{ active: activeRoom === room.id }">
      <rect :x="room.x" :y="room.y" :width="room.w" :height="room.h" rx="2" />
      <template v-if="showLabels">
        <text :x="room.x + room.w / 2" :y="room.y + room.h / 2 - 5" text-anchor="middle">{{ room.name }}</text>
        <text class="room-code" :x="room.x + room.w / 2" :y="room.y + room.h / 2 + 13" text-anchor="middle">{{ room.id }} · {{ room.people }}人</text>
      </template>
    </g>

    <g v-if="showDevices" class="devices">
      <g v-for="(p, i) in [[65,65],[170,65],[300,65],[420,65],[550,65],[660,65],[65,225],[170,225],[300,225],[420,225],[550,225],[660,225]]" :key="i" :transform="`translate(${p[0]} ${p[1]})`">
        <circle r="6" /><circle r="2" /><path d="M-9 0h-4M9 0h4M0-9v-4M0 9v4" />
      </g>
      <g class="hydrant"><rect x="226" y="150" width="13" height="20" /><text x="232" y="164">H</text><rect x="466" y="205" width="13" height="20" /><text x="472" y="219">H</text></g>
      <g class="exit"><path d="M7 343h34" /><text x="24" y="369" text-anchor="middle">安全出口 A</text><path d="M704 343h34" /><text x="720" y="369" text-anchor="middle">安全出口 B</text></g>
    </g>

    <g v-if="showRoute" class="route-layer" filter="url(#glow)">
      <path d="M365 265 L365 190 L120 190 L120 345 L15 345" />
      <path d="M590 265 L590 190 L670 190 L670 345 L738 345" />
      <path class="route-alt" d="M130 260 L220 260 L220 190 L670 190 L670 345 L738 345" />
    </g>
    <g v-if="showRoute" class="fire-marker" transform="translate(365 265)"><circle r="23" /><circle r="13" /><text y="5" text-anchor="middle">火</text></g>
    <g v-if="showRoute" class="people">
      <g v-for="(p, i) in movedPeople" :key="i" :transform="`translate(${p[0]} ${p[1]})`"><circle r="4" /><path d="M0 4v8m-5 7 5-7 5 7M0 7l-5 5M0 7l5 5" /></g>
    </g>

    <text x="24" y="20" class="cad-caption">FS-EDU-01 / 教学楼标准层平面图 / 1:100</text>
    <g transform="translate(727 35)" class="north"><path d="M0 22V0l-7 10h14z" /><text x="0" y="33" text-anchor="middle">N</text></g>
  </svg>
</template>

<style scoped>
.cad-plan{width:100%;height:100%;display:block}.walls{vector-effect:non-scaling-stroke}.room-area rect{fill:rgba(31,111,170,.06);stroke:rgba(72,198,239,.25);stroke-width:1;transition:.3s}.room-area text{fill:#c2dfec;font-size:12px;font-weight:600;letter-spacing:.4px}.room-area .room-code{fill:#83aabf;font-size:11px}.room-area:hover rect,.room-area.active rect{fill:rgba(255,77,104,.18);stroke:#ff5b70;filter:url(#glow)}.devices circle{fill:#071a33;stroke:#41dcff;stroke-width:1}.devices path{stroke:#41dcff;stroke-width:1}.hydrant rect{fill:#ff4968;stroke:#ff9aab}.hydrant text{fill:#fff;font-size:11px;text-anchor:middle}.exit path{stroke:#2be0a5;stroke-width:4}.exit text{fill:#7bf7d4;font-size:11px;font-weight:600}.route-layer path{fill:none;stroke:#2be0a5;stroke-width:4;stroke-dasharray:12 8;animation:route 1s linear infinite;marker-end:url(#arrow)}.route-layer .route-alt{stroke:#39bcff;stroke-width:2;opacity:.8}.fire-marker>circle:first-child{fill:rgba(255,52,82,.15);stroke:#ff3b5c;animation:pulse 1.4s ease-out infinite}.fire-marker>circle:nth-child(2){fill:#ff365a}.fire-marker text{fill:#fff;font-size:11px;font-weight:800}.people circle{fill:#ffd76b}.people path{fill:none;stroke:#ffd76b;stroke-width:1.5}.cad-caption{fill:#7bbbd1;font-size:11px;letter-spacing:.8px}.north path{fill:#48cef7}.north text{fill:#a8d7e6;font-size:11px;font-weight:600}@keyframes route{to{stroke-dashoffset:-20}}@keyframes pulse{50%{r:30;opacity:.25}100%{r:23;opacity:1}}
</style>

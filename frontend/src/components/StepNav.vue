<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Check, ChevronDown } from 'lucide-vue-next'

const route = useRoute()
const router = useRouter()
const steps = router.getRoutes()
  .filter(({ meta }) => Number(meta.step) > 0)
  .sort((a, b) => Number(a.meta.step) - Number(b.meta.step))
  .map(({ path, meta }) => ({ path, label: String(meta.title) }))
const open = ref(false)
const root = ref<HTMLElement | null>(null)
const menu = ref<HTMLElement | null>(null)

const currentIndex = computed(() => {
  const index = steps.findIndex(step => step.path === route.path)
  return index === -1 ? 0 : index
})

const toggle = () => {
  if (open.value) {
    open.value = false
    return
  }
  open.value = true
  nextTick(() => {
    const active = menu.value?.querySelector<HTMLElement>('button.active')
    active?.focus()
  })
}

const pick = (path: string) => {
  open.value = false
  if (path !== route.path) router.push(path)
}

const onDocumentClick = (event: MouseEvent) => {
  if (root.value && !root.value.contains(event.target as Node)) open.value = false
}

const onDocumentKeydown = (event: KeyboardEvent) => {
  if (event.key === 'Escape') open.value = false
}

const onMenuKeydown = (event: KeyboardEvent) => {
  if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
  event.preventDefault()
  const items = Array.from(menu.value?.querySelectorAll<HTMLElement>('button') ?? [])
  if (!items.length) return
  const index = items.indexOf(document.activeElement as HTMLElement)
  const next = event.key === 'ArrowDown'
    ? (index + 1) % items.length
    : (index - 1 + items.length) % items.length
  items[next]?.focus()
}

onMounted(() => {
  document.addEventListener('click', onDocumentClick)
  document.addEventListener('keydown', onDocumentKeydown)
})
onBeforeUnmount(() => {
  document.removeEventListener('click', onDocumentClick)
  document.removeEventListener('keydown', onDocumentKeydown)
})
</script>

<template>
  <div ref="root" class="step-nav">
    <button
      type="button"
      class="step-nav-btn"
      aria-haspopup="menu"
      :aria-expanded="open"
      aria-label="切换推演步骤"
      @click.stop="toggle"
    >
      <i class="step-nav-line"></i>
      <span>步骤 {{ currentIndex + 1 }} / {{ steps.length }}</span>
      <ChevronDown :size="12" :class="{ rotated: open }" />
    </button>
    <Transition name="step-menu">
      <div
        v-if="open"
        ref="menu"
        class="step-menu"
        role="menu"
        aria-label="推演步骤列表"
        @keydown="onMenuKeydown"
      >
        <button
          v-for="(step, index) in steps"
          :key="step.path"
          type="button"
          role="menuitem"
          :class="{ active: index === currentIndex }"
          @click.stop="pick(step.path)"
        >
          <span class="step-menu-no">{{ String(index + 1).padStart(2, '0') }}</span>
          <span class="step-menu-label">{{ step.label }}</span>
          <Check v-if="index === currentIndex" :size="14" />
        </button>
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.step-nav { position: relative; display: inline-block; }
.step-nav-btn { min-height: 26px; display: inline-flex; align-items: center; gap: 6px; margin: 0 0 0 -8px; padding: 0 8px; color: #2563eb; border: 0; border-radius: 6px; background: transparent; font-size: 11px; font-weight: 600; letter-spacing: .02em; transition: background .15s ease, color .15s ease; }
.step-nav-btn:hover, .step-nav-btn[aria-expanded="true"] { color: #1d4ed8; background: #e5efff; }
.step-nav-line { display: inline-block; width: 16px; height: 2px; background: currentColor; }
.step-nav-btn svg { color: #5b8def; transition: transform .18s ease; }
.step-nav-btn svg.rotated { transform: rotate(180deg); }
.step-menu { position: absolute; z-index: 40; top: calc(100% + 8px); left: -8px; width: 208px; padding: 6px; border: 1px solid var(--color-border); border-radius: 8px; background: #fff; box-shadow: 0 12px 30px rgba(15, 42, 90, .16); }
.step-menu button { width: 100%; min-height: 36px; display: flex; align-items: center; gap: 8px; padding: 0 9px; color: #475569; border: 0; border-radius: 5px; background: transparent; font-size: 11px; text-align: left; transition: background .14s ease, color .14s ease; }
.step-menu button:hover { color: #1d4ed8; background: #f0f6ff; }
.step-menu button.active { color: #1d4ed8; background: #eff6ff; font-weight: 600; }
.step-menu-no { color: #94a3b8; font: 11px var(--font-mono); }
.step-menu button.active .step-menu-no { color: #2563eb; }
.step-menu-label { flex: 1; }
.step-menu-enter-active, .step-menu-leave-active { transition: opacity .14s ease, transform .14s ease; }
.step-menu-enter-from, .step-menu-leave-to { opacity: 0; transform: translateY(-4px); }
</style>

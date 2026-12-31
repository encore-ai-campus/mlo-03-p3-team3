<script setup>
import { useEscape } from '../../composables/escape'
import { useCover } from '../../composables/exposure'

// 검색·알림 공용 397px 패널. 바깥을 누르거나 Esc를 누르면 닫힌다.
defineProps({ label: { type: String, required: true } })
const emit = defineEmits(['close'])
useEscape(() => emit('close'))
useCover()
</script>

<template>
  <div class="scrim" @click.self="emit('close')">
    <section class="drawer" role="dialog" :aria-label="label">
      <slot />
    </section>
  </div>
</template>

<style scoped>
.scrim { position: fixed; inset: 0 0 0 var(--side); background: #ffffff73; z-index: 3; }
.drawer { width: min(397px,100%); height: 100%; background: white; border-radius: 0 16px 16px 0; box-shadow: 4px 0 24px #0002; overflow: auto; display: flex; flex-direction: column; }
/* 왼쪽 메뉴에서 밀려 나오듯 열린다. */
.scrim { animation: scrim-in .2s ease-out; }
.drawer { animation: drawer-in .25s var(--ease-out); }
@keyframes scrim-in { from { background: #fff0; } }
@keyframes drawer-in { from { opacity: 0; transform: translateX(-32px); } }
@media (prefers-reduced-motion: reduce) { .drawer { animation: scrim-in .15s ease-out; } }
@media(max-width:720px) { .drawer { width: 100%; border-radius: 0; } .scrim { bottom: calc(57px + env(safe-area-inset-bottom)); } }
</style>

<script setup>
import { onMounted, ref } from 'vue'

// 사진을 화면 가득 크게 본다. 바깥이나 닫기를 누르거나 Esc를 누르면 닫힌다.
defineProps({ src: { type: String, required: true }, label: { type: String, required: true } })
const emit = defineEmits(['close'])
const dialog = ref(null)
onMounted(() => dialog.value.showModal())
</script>

<template>
  <dialog ref="dialog" :aria-label="label" @click.self="dialog.close()" @close="emit('close')">
    <button class="close" type="button" aria-label="닫기" @click="dialog.close()">
      <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 4l16 16M20 4 4 20" /></svg>
    </button>
    <img :src="src" :alt="label">
  </dialog>
</template>

<style scoped>
/* 창을 화면 전체로 펴서 사진 바깥 어디를 눌러도 닫히게 한다. */
dialog { width: 100%; height: 100%; max-width: none; max-height: none; border: 0; padding: 16px; background: transparent; }
dialog[open] { display: grid; place-items: center; }
dialog::backdrop { background: #000c; }
img { max-width: 92vw; max-height: 88dvh; border-radius: 8px; background: white; transition: opacity .2s var(--ease-out), transform .2s var(--ease-out); }
.close { position: fixed; top: calc(12px + env(safe-area-inset-top)); right: 12px; width: 44px; height: 44px; color: white; }
.close:focus-visible { outline-color: white; }
@starting-style { img { opacity: 0; transform: scale(.96); } }
@media (prefers-reduced-motion: reduce) { img { transition: none; } }
</style>

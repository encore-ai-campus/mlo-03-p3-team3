<script setup>
import { onMounted, ref } from 'vue'
import UserIcon from './UserIcon.vue'

// 사진을 화면 가득 크게 보여 준다. 바깥을 누르거나 Esc를 누르면 닫힌다.
defineProps({ src: { type: String, required: true }, alt: { type: String, required: true } })
const emit = defineEmits(['close'])
const dialog = ref(null)
onMounted(() => dialog.value.showModal())
</script>

<template>
  <dialog ref="dialog" aria-label="사진 크게 보기" @click.self="dialog.close()" @close="emit('close')">
    <button class="close" type="button" aria-label="닫기" @click="dialog.close()"><UserIcon name="close" /></button>
    <img :src="src" :alt="alt">
  </dialog>
</template>

<style scoped>
/* 창을 화면 전체로 펴서 사진 바깥 어디를 눌러도 닫히게 한다. */
dialog { width: 100%; height: 100%; max-width: none; max-height: none; border: 0; padding: 0; background: transparent; }
dialog[open] { display: grid; place-items: center; }
dialog::backdrop { background: #000d; }
img { max-width: 92vw; max-height: 88dvh; border-radius: 4px; background: white; transition: opacity .2s var(--ease-out), transform .2s var(--ease-out); }
.close { position: fixed; z-index: 1; top: calc(12px + env(safe-area-inset-top)); right: 12px; width: 44px; height: 44px; border-radius: 50%; background: #0008; color: white; }
.close:focus-visible { outline-color: white; }
@starting-style { img { opacity: 0; transform: scale(.96); } }
@media (prefers-reduced-motion: reduce) { img { transition: none; } }
</style>

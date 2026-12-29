<script setup>
import { onMounted, ref } from 'vue'

// 프로필 사진 확대 보기. 작은 사진(src)을 먼저 깔고 큰 사진(detail)을 다 받으면 그 위에 겹친다.
defineProps({
  handle: { type: String, required: true },
  src: { type: String, required: true },
  detail: { type: String, default: '' },
})
const emit = defineEmits(['close'])
const dialog = ref(null)
onMounted(() => dialog.value.showModal())
</script>

<template>
  <dialog ref="dialog" :aria-label="handle + '님의 프로필 사진'" @click.self="dialog.close()" @close="emit('close')">
    <button class="close" type="button" aria-label="닫기" @click="dialog.close()">
      <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 4l16 16M20 4 4 20" /></svg>
    </button>
    <div class="photo">
      <img :src="src" :alt="handle + '님의 프로필 사진'">
      <img v-if="detail" :src="detail" alt="" @error="$event.target.remove()">
    </div>
  </dialog>
</template>

<style scoped>
/* 창을 화면 전체로 펴서 사진 바깥 어디를 눌러도 닫히게 한다. */
dialog { width: 100%; height: 100%; max-width: none; max-height: none; border: 0; padding: 16px; background: transparent; }
dialog[open] { display: grid; place-items: center; }
dialog::backdrop { background: #000c; }
.photo { display: grid; width: min(480px, 84vw, 72dvh); aspect-ratio: 1; border-radius: 50%; overflow: hidden; transition: opacity .2s var(--ease-out), transform .2s var(--ease-out); }
.photo img { grid-area: 1 / 1; width: 100%; height: 100%; min-height: 0; object-fit: cover; }
.close { position: fixed; top: calc(12px + env(safe-area-inset-top)); right: 12px; width: 44px; height: 44px; color: white; }
.close:focus-visible { outline-color: white; }
@starting-style { .photo { opacity: 0; transform: scale(.96); } }
@media (prefers-reduced-motion: reduce) { .photo { transition: none; } }
</style>

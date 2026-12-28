<script setup>
defineProps({ src: { type: String, default: '' }, name: { type: String, required: true } })
</script>
<template>
  <span class="thumb" aria-hidden="true">
    <img v-if="src" :src="src" alt="" loading="lazy">
    <template v-else>{{ name.slice(0, 8) }}</template>
  </span>
</template>
<style scoped>
/* 사진 없는 글은 SNS의 글 카드와 같은 기본 배경에 제목을 보여 준다. */
.thumb { width: var(--size, 56px); aspect-ratio: 1; flex: none; display: grid; place-items: center; overflow: hidden; border-radius: 8px; background: #f6efdf; color: #563d24; font-size: 11px; font-weight: 700; line-height: 1.3; text-align: center; padding: 4px; }
img { width: calc(100% + 8px); height: calc(100% + 8px); margin: -4px; object-fit: cover; }
</style>

<script setup>
defineProps({
  handle: { type: String, required: true },
  name: { type: String, default: '' },
  src: { type: String, default: '' },
})
</script>
<template>
  <span class="avatar" aria-hidden="true">
    <img v-if="src" :src="src" alt="">
    <svg v-else viewBox="0 0 36 36" fill="currentColor"><circle cx="18" cy="14" r="6.5" /><path d="M18 23c-7.2 0-12.5 4.6-12.5 11v2h25v-2c0-6.4-5.3-11-12.5-11Z" /></svg>
  </span>
</template>
<style scoped>
.avatar { width: var(--size, 36px); aspect-ratio: 1; border-radius: 50%; background: #e9ebee; color: #8a919c; display: inline-grid; place-items: center; flex: none; overflow: hidden; }
img, svg { width: 100%; height: 100%; object-fit: cover; }
</style>

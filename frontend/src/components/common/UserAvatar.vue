<script setup>
defineProps({
  handle: { type: String, required: true },
  name: { type: String, default: '' },
  src: { type: String, default: '' },
})
</script>
<template>
  <span class="avatar" :class="'tone' + (handle.length % 5)" aria-hidden="true">
    <img v-if="src" :src="src" alt="">
    <template v-else>{{ (name || handle)[0] }}</template>
  </span>
</template>
<style scoped>
.avatar { width: var(--size, 36px); aspect-ratio: 1; border-radius: 50%; background: #e8eeff; color: #0b3ba8; display: inline-grid; place-items: center; font-weight: bold; flex: none; overflow: hidden; }
img { width: 100%; height: 100%; object-fit: cover; }
.tone1 { background: #fde7ea; color: #9f1239; }
.tone2 { background: #e3f4ee; color: #0f4535; }
.tone3 { background: #ede9fe; color: #4c1d95; }
.tone4 { background: #fef3c7; color: #78350f; }
</style>

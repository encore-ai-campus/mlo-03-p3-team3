<script setup>
import { account } from '../../stores/demo'
defineProps({ handle: { type: String, required: true } })
</script>
<template>
  <span class="avatar" :class="handle" aria-hidden="true">
    <img v-if="account(handle)?.avatar_url" :src="account(handle).avatar_url" alt="">
    <template v-else>{{ account(handle)?.nickname[0] }}</template>
  </span>
</template>
<style scoped>
.avatar { width: var(--size, 36px); aspect-ratio: 1; border-radius: 50%; background: #e8eeff; color: #0b3ba8; display: inline-grid; place-items: center; font-weight: bold; flex: none; overflow: hidden; }
img { width: 100%; height: 100%; object-fit: cover; }
.harin_night { background: #fde7ea; color: #9f1239; }
.minjae_cook { background: #e3f4ee; color: #0f4535; }
.taeo_map { background: #ede9fe; color: #4c1d95; }
.seoyeon_log { background: #fef3c7; color: #78350f; }
</style>

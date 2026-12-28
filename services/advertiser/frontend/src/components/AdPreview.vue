<script setup>
import AdThumb from './AdThumb.vue'

defineProps({ image: { type: String, default: '' }, headline: { type: String, default: '' }, body: { type: String, default: '' } })
</script>
<template>
  <figure>
    <AdThumb :src="image" :name="headline || '제목'" />
    <figcaption><strong>{{ headline || '제목' }}</strong><p>{{ body || '설명' }}</p></figcaption>
  </figure>
</template>
<style scoped>
figure { margin: 0; border: 1px solid var(--line); border-radius: 12px; overflow: hidden; background: white; }
.thumb { --size: 100%; border-radius: 0; font-size: 20px; }
figcaption { padding: 14px 16px; }
p { white-space: pre-line; }
</style>

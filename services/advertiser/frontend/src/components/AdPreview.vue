<script setup>
import AdThumb from './AdThumb.vue'

defineProps({ image: { type: String, default: '' }, headline: { type: String, default: '' }, body: { type: String, default: '' }, button: { type: String, required: true } })
</script>
<template>
  <figure>
    <AdThumb :src="image" :name="headline || '제목'" />
    <div class="visit">{{ button }}<span aria-hidden="true">›</span></div>
    <figcaption><strong>{{ headline || '제목' }}</strong><p>{{ body || '설명' }}</p></figcaption>
  </figure>
</template>
<style scoped>
figure { margin: 0; border: 1px solid var(--line); border-radius: 12px; overflow: hidden; background: white; }
.thumb { --size: 100%; border-radius: 0; font-size: 20px; }
/* SNS 피드 광고의 버튼과 같은 모양 */
.visit { display: flex; align-items: center; justify-content: space-between; min-height: 48px; padding: 0 16px; background: #0757db; color: white; font-weight: 700; }
figcaption { padding: 14px 16px; }
p { white-space: pre-line; }
</style>

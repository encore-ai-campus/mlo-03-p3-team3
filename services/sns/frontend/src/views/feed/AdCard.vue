<script setup>
// 피드 사이의 광고. 숨기면 측정을 끝내고 되돌리기 안내로 바꾼다.
import AdPost from './AdPost.vue'
import AdHidden from './AdHidden.vue'

defineProps({
  ad: { type: Object, required: true },
  surface: { type: String, required: true },
  position: { type: Number, required: true },
})
// '' | 'hidden' | 'reported'
const hidden = defineModel('hidden', { type: String, default: '' })
</script>
<template>
  <AdHidden v-if="hidden" :creative-id="ad.creative.id" :reported="hidden === 'reported'" @undo="hidden = ''" />
  <AdPost v-else :ad="ad" :surface="surface" :position="position" @hidden="hidden = $event" />
</template>

<script setup>
// 피드 사이의 광고. 숨기면 측정을 끝내고 되돌리기 안내로 바꾼다.
import AdPost from './AdPost.vue'
import HiddenNotice from './HiddenNotice.vue'
import { ads } from '../../api/user'

defineProps({
  ad: { type: Object, required: true },
  surface: { type: String, required: true },
  position: { type: Number, required: true },
})
// '' | 'hidden' | 'reported'
const hidden = defineModel('hidden', { type: String, default: '' })
</script>
<template>
  <HiddenNotice
    v-if="hidden"
    title="이 광고를 숨겼어요"
    :note="hidden === 'reported' ? '신고 결과는 설정의 신고 내역에서 볼 수 있어요.' : '이 광고는 다시 보이지 않아요.'"
    :restore="() => ads.hide(ad.creative.id, false)"
    @undo="hidden = ''"
  />
  <AdPost v-else :ad="ad" :surface="surface" :position="position" @hidden="hidden = $event" />
</template>

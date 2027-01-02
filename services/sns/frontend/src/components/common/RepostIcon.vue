<script setup>
import { ref, watch } from 'vue'
import UserIcon from './UserIcon.vue'

// on은 리포스트한 상태, turns는 리포스트를 누른 횟수다. 누를 때마다 지금 각도에서 한 바퀴를 더 돈다.
const props = defineProps({ on: Boolean, turns: { type: Number, default: 0 } })
// 누른 것이 아니라 실패해 되돌아온 체크는 기다리지 않고 나타난다.
const spun = ref(false)
watch(() => [props.on, props.turns], ([, now], [, before]) => { spun.value = now !== before })
</script>
<template>
  <i class="repost-icon" :class="{ on, spun }"><UserIcon name="repost" :style="{ transform: `rotate(${turns * 360}deg)` }" /><UserIcon class="check" name="check" /></i>
</template>
<style scoped>
.repost-icon { display: grid; }
.repost-icon svg { grid-area: 1 / 1; transition: transform .45s ease-out; }
.repost-icon .check { opacity: 0; transform: scale(.9); transition: opacity .12s ease-out, transform .12s ease-out; }
.repost-icon.on .check { opacity: 1; transform: none; }
.repost-icon.on.spun .check { transition-delay: .36s; }
@media (prefers-reduced-motion: reduce) {
  .repost-icon svg { transition: none; }
  .repost-icon .check { transform: none; transition: opacity .12s ease-out; }
  .repost-icon.on.spun .check { transition-delay: 0s; }
}
</style>

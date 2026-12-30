<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { when } from '../../views/admin/format'
import { ago } from '../../views/admin/numbers'
// since는 화면에 보이는 값이 집계된 시각(ms). 다음 갱신 때까지 1초마다 지난 시간을 센다.
const props = defineProps({ since: { type: Number, required: true } })
const now = ref(Date.now())
const text = computed(() => ago((now.value - props.since) / 1000))
let timer
onMounted(() => { timer = setInterval(() => { now.value = Date.now() }, 1000) })
onUnmounted(() => clearInterval(timer))
</script>
<template>
  <span class="live"><i aria-hidden="true"></i><span>집계 완료 {{ when(since) }} · {{ text }}</span></span>
</template>
<style scoped>
.live {display:inline-flex;align-items:center;gap:10px;height:36px;padding:0 14px;border-radius:9px;font-size:13px;line-height:1;font-weight:500;white-space:nowrap;font-variant-numeric:tabular-nums;color:#13745c;background:#e2f7ee}
/* 한글은 줄 가운데보다 조금 아래에 그려져 점과 높이를 맞춘다. */
.live > span {padding-bottom:1px}
i {position:relative;flex:none;width:8px;height:8px;border-radius:50%;background:#12a67c}
i::after {content:'';position:absolute;inset:0;border-radius:50%;background:#12a67c;animation:beat 1.6s cubic-bezier(.23,1,.32,1) infinite}
@keyframes beat {from {transform:scale(1);opacity:.6} to {transform:scale(2.2);opacity:0}}
@media(prefers-reduced-motion:reduce) {i::after {animation:none;opacity:0}}
</style>

<script setup>
import { computed } from 'vue'
const props = defineProps({ report: { type: Object, required: true } })
const labels = { volume: '검색량', quality: '검색 품질', comparison: '기간 비교' }
const states = { unchecked: '검사 기록 없음', partial: '일부 검사 미실행', error: '검사 상태 확인 실패', pass: '검사 통과' }
const affectedDays = computed(() => {
  const dates = new Map()
  for (const {day, metrics} of props.report.quality_warning?.affected || []) {
    if (!dates.has(day)) dates.set(day, new Set())
    for (const metric of metrics) dates.get(day).add(labels[metric])
  }
  return [...dates].map(([day,names]) => day + ' · ' + [...names].join(', '))
})
</script>
<template>
  <div v-if="affectedDays.length" class="panel stack" role="alert">
    <strong>검색 데이터 품질 경고</strong>
    <span>아래 지표는 재검사 전까지 해석에 주의하세요. 상세 이력은 Grafana의 검색 배치 실행 이력에서 확인할 수 있습니다.</span>
    <details>
      <summary>{{ affectedDays[0] }}{{ affectedDays.length>1 ? ' 외 '+(affectedDays.length-1)+'일' : '' }}</summary>
      <p v-for="line in affectedDays" :key="line">{{ line }}</p>
    </details>
  </div>
  <small v-else-if="states[report.quality_checks]" class="muted">검색 데이터 품질 · {{ states[report.quality_checks] }}</small>
</template>

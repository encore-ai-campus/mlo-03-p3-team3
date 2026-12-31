<script setup>
import { computed } from 'vue'
import { countText, dayText, wonText } from '../campaign'

// 하루 클릭과 가상 광고비. value가 null인 날은 0이 아니라 집계되지 않은 날이다.
const props = defineProps({ days: { type: Array, required: true } })
const top = computed(() => Math.max(1, ...props.days.map(day => day.clicks ?? 0)))
// 날이 많으면 값은 표에서 보고, 날짜는 처음과 가운데, 끝만 적는다.
const roomy = computed(() => props.days.length <= 10)
const marks = computed(() => [0, Math.floor((props.days.length - 1) / 2), props.days.length - 1].map(index => props.days[index]))
const text = day => day.clicks == null ? '자료 없음' : countText(day.clicks) + '회'
const label = computed(() => {
  const best = props.days.reduce((a, b) => (b.clicks ?? -1) > (a.clicks ?? -1) ? b : a)
  return `하루 클릭. ${dayText(props.days[0].date)}부터 ${dayText(props.days.at(-1).date)}까지이고 가장 많은 날은 ${dayText(best.date)} ${text(best)}입니다. 날짜별 값은 아래 표에 있습니다.`
})
</script>
<template>
  <section class="box num">
    <h2>하루 클릭</h2>
    <div class="plot" :class="{ roomy }" role="img" :aria-label="label">
      <div v-for="day in days" :key="day.date" class="day" :title="`${dayText(day.date)} ${text(day)}`">
        <div class="column"><strong v-if="roomy && day.clicks != null">{{ countText(day.clicks) }}</strong><i :class="{ none: day.clicks == null }" :style="{ height: day.clicks == null ? '2px' : day.clicks / top * 85 + '%' }"></i></div>
        <p v-if="roomy">{{ dayText(day.date) }}<small>{{ day.clicks == null ? '자료 없음' : wonText(day.spend) }}</small></p>
      </div>
    </div>
    <p v-if="!roomy" class="marks" aria-hidden="true"><span v-for="day in marks" :key="day.date">{{ dayText(day.date) }}</span></p>
    <details>
      <summary>표로 보기</summary>
      <div class="scroll"><table>
        <thead><tr><th scope="col">날짜</th><th scope="col">클릭</th><th scope="col">가상 광고비</th></tr></thead>
        <tbody><tr v-for="day in [...days].reverse()" :key="day.date"><td>{{ dayText(day.date) }}</td><td>{{ text(day) }}</td><td>{{ wonText(day.spend) }}</td></tr></tbody>
      </table></div>
    </details>
  </section>
</template>
<style scoped>
.plot { display: flex; gap: 2px; margin-top: 8px; }
.roomy { gap: 12px; }
.day { flex: 1; min-width: 0; }
.column { height: 170px; display: flex; flex-direction: column; justify-content: flex-end; align-items: center; border-bottom: 1px solid var(--line); }
.column strong { margin-bottom: 4px; font-size: 15px; }
i { width: 100%; max-width: 56px; border-radius: 4px 4px 0 0; background: var(--blue); }
.none { background: #e4e4e4; }
p { padding-top: 8px; font-size: 13px; text-align: center; }
.marks { display: flex; justify-content: space-between; color: var(--muted); }
small { display: block; color: var(--muted); font-size: 12px; }
details { margin-top: 8px; font-size: 13px; }
summary { width: fit-content; min-height: 32px; display: flex; align-items: center; color: var(--blue-dark); font-weight: 700; cursor: pointer; }
.scroll { max-height: 240px; overflow: auto; border: 1px solid var(--line); border-radius: 8px; }
table { width: 100%; border-collapse: collapse; }
th, td { padding: 8px 14px; text-align: right; border-bottom: 1px solid var(--soft); }
th:first-child, td:first-child { text-align: left; }
@media (max-width: 860px) { .roomy { gap: 4px; } .roomy p { font-size: 11px; } small { font-size: 10px; } }
</style>

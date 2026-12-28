<script setup>
import { computed, ref, watch } from 'vue'
import { reports } from '../api'
import { clickRate, countText, lastDays, nextDay, STATES } from '../campaign'
import AdThumb from '../components/AdThumb.vue'

const emit = defineEmits(['expired'])
const today = lastDays(1).until
const from = ref(lastDays(30).from)
const until = ref(today)
const items = ref(null)
const loading = ref(false)
const error = ref('')
let latest = 0

const picked = n => until.value === today && from.value === lastDays(n).from
function pick(n) {
  from.value = lastDays(n).from
  until.value = today
}
async function load() {
  const request = ++latest
  error.value = ''
  if (!from.value || !until.value || from.value > until.value) {
    error.value = '시작일은 종료일보다 늦을 수 없어요.'
    loading.value = false
    return
  }
  loading.value = true
  try {
    const result = await reports(from.value, nextDay(until.value))
    if (request === latest) items.value = result.items
  } catch (err) {
    if (err.status === 401) emit('expired')
    else if (request === latest) error.value = err.message
  } finally {
    if (request === latest) loading.value = false
  }
}
watch([from, until], load, { immediate: true })
const waiting = computed(() => items.value?.some(item => !item.results))
</script>
<template>
  <section>
    <h1>성과</h1>
    <div class="filters">
      <div class="period" role="group" aria-label="기간">
        <button v-for="n in [7, 30, 90]" :key="n" :aria-pressed="picked(n)" @click="pick(n)">{{ n }}일</button>
      </div>
      <div class="dates">
        <input v-model="from" type="date" :max="until" aria-label="시작일"> ~ <input v-model="until" type="date" :min="from" :max="today" aria-label="종료일">
      </div>
    </div>
    <div v-if="error" class="alert" role="alert">{{ error }} <button class="btn line" @click="load">다시 시도</button></div>
    <div v-else-if="!items" class="skeleton loading" role="status" aria-label="성과를 불러오는 중"></div>
    <div v-else-if="!items.length" class="empty"><h2>이 기간에 내보낸 광고가 없어요</h2><p class="sub">기간을 넓혀 보거나 광고를 시작해 보세요.</p><a class="btn" href="#/ads">광고 보기</a></div>
    <template v-else>
      <table :class="{ stale: loading }">
        <thead><tr><th scope="col">광고</th><th scope="col">내보낸 횟수</th><th scope="col">화면에서 본 횟수</th><th scope="col">본 사람</th><th scope="col">클릭</th><th scope="col">클릭률</th></tr></thead>
        <tbody>
          <tr v-for="item in items" :key="item.id">
            <th scope="row"><a :href="'#/ads/' + item.id"><AdThumb :src="item.image_url || ''" :name="item.name" /><span><strong>{{ item.name }}</strong><small>{{ STATES[item.state].label }}</small></span></a></th>
            <td data-label="내보낸 횟수">{{ countText(item.served) }}</td>
            <td data-label="화면에서 본 횟수">{{ countText(item.results?.viewable) }}</td>
            <td data-label="본 사람">{{ countText(item.results?.reach) }}</td>
            <td data-label="클릭">{{ countText(item.results?.clicks) }}</td>
            <td data-label="클릭률">{{ clickRate(item.results) }}</td>
          </tr>
        </tbody>
      </table>
      <p class="sub note">클릭률은 화면에서 본 횟수 가운데 클릭한 비율이에요.<template v-if="waiting"> '-'는 아직 집계되지 않은 숫자예요.</template></p>
    </template>
  </section>
</template>
<style scoped>
.filters { display: flex; flex-wrap: wrap; align-items: center; gap: 12px 20px; margin: 20px 0 24px; }
.period { display: flex; gap: 4px; padding: 4px; border-radius: 10px; background: var(--soft); }
.period button { min-height: 36px; padding: 0 16px; border-radius: 7px; font-weight: 500; }
.period [aria-pressed=true] { background: white; font-weight: 700; }
.dates { display: flex; align-items: center; gap: 8px; }
.dates input { min-height: 44px; min-width: 0; padding: 0 12px; border: 1px solid var(--line); border-radius: 8px; background: white; }
.loading { height: 260px; }
table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; transition: opacity .15s ease; }
.stale { opacity: .5; }
thead th { padding: 10px 8px; color: var(--muted); font-size: 13px; font-weight: 500; text-align: right; border-bottom: 1px solid var(--line); }
thead th:first-child { text-align: left; }
tbody th { padding: 12px 8px 12px 0; text-align: left; font-weight: 400; }
tbody tr { border-bottom: 1px solid var(--soft); }
td { padding: 12px 8px; text-align: right; font-size: 15px; }
th a { display: flex; align-items: center; gap: 14px; }
th a:hover strong { text-decoration: underline; }
th strong, th small { display: block; }
th small { color: var(--muted); font-size: 13px; }
.note { margin-top: 14px; font-size: 13px; }
@media (max-width: 760px) {
  thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  table, tbody { display: block; }
  tr { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 16px; padding: 16px 0; }
  tbody th { grid-column: 1 / -1; padding: 0; }
  td { padding: 0; text-align: left; font-weight: 700; }
  td::before { content: attr(data-label); display: block; color: var(--muted); font-size: 12px; font-weight: 400; }
  .dates { width: 100%; }
  .dates input { flex: 1; font-size: 16px; }
}
</style>

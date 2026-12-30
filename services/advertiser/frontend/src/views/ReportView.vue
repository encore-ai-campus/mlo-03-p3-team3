<script setup>
import { computed, ref, watch } from 'vue'
import { insights, reports } from '../api'
import { clickRate, countText, dayText, lastDays, nextDay, STATES, wonText } from '../campaign'
import AdThumb from '../components/AdThumb.vue'

const emit = defineEmits(['expired'])
const today = lastDays(1).until
const from = ref(lastDays(30).from)
const until = ref(today)
const UNITS = { campaign: '광고별', group: '그룹별', creative: '소재별', day: '날짜별' }
const unit = ref('campaign')
const items = ref(null)
const total = ref(0)
const aggregation = ref('')
const analysis = ref(null)
const loading = ref(false)
const error = ref('')
// 표에 지금 그려진 단위. 새 결과가 오기 전에는 이전 표를 유지한다.
const shown = ref('campaign')
let latest = 0

const picked = n => until.value === today && from.value === lastDays(n).from
function pick(n) {
  from.value = lastDays(n).from
  until.value = today
}
async function load() {
  const request = ++latest
  analysis.value = null
  aggregation.value = ''
  error.value = ''
  if (!from.value || !until.value || from.value > until.value) {
    error.value = '시작일은 종료일보다 늦을 수 없어요.'
    loading.value = false
    return
  }
  loading.value = true
  try {
    const period = { from: from.value, to: nextDay(until.value) }
    const cutoff = until.value === today ? today : period.to
    if (from.value >= cutoff) analysis.value = { state: 'missing' }
    else insights({ from: period.from, to: cutoff }).then(data => {
      if (request === latest) analysis.value = data
    }).catch(() => {
      if (request === latest) analysis.value = { state: 'unavailable' }
    })
    const result = await reports({ ...period, group_by: unit.value, size: 100 })
    if (request === latest) {
      aggregation.value = result.aggregation
      items.value = result.items
      total.value = result.total
      shown.value = result.group_by
    }
  } catch (err) {
    if (err.status === 401) emit('expired')
    else if (request === latest) error.value = err.message
  } finally {
    if (request === latest) loading.value = false
  }
}
watch([from, until, unit], load, { immediate: true })
const waiting = computed(() => items.value?.some(item => !item.results))
</script>
<template>
  <section>
    <h1>성과</h1>
    <p class="sub">기본 집계는 실제 회원과 가상 회원을 구분하지 않아요.</p>
    <div class="filters">
      <div class="period" role="group" aria-label="기간">
        <button v-for="n in [7, 30, 90]" :key="n" :aria-pressed="picked(n)" @click="pick(n)">{{ n }}일</button>
      </div>
      <select v-model="unit" class="pick" aria-label="나누어 보기"><option v-for="(label, key) in UNITS" :key="key" :value="key">{{ label }}</option></select>
      <div class="dates">
        <input v-model="from" type="date" :max="until" aria-label="시작일"> ~ <input v-model="until" type="date" :min="from" :max="today" aria-label="종료일">
      </div>
    </div>
    <p v-if="aggregation === 'unavailable'" class="alert">노출과 클릭을 조회하지 못했어요. 송출과 광고비는 확인할 수 있어요.</p>
    <p v-else-if="aggregation === 'missing'" class="sub">이 기간에 집계된 노출과 클릭 자료가 없어요.</p>
    <div v-if="error" class="alert" role="alert">{{ error }} <button class="btn line" @click="load">다시 시도</button></div>
    <div v-else-if="!items" class="skeleton loading" role="status" aria-label="성과를 불러오는 중"></div>
    <div v-else-if="!items.length" class="empty"><h2>이 기간에 내보낸 광고가 없어요</h2><p class="sub">기간을 넓혀 보거나 광고를 시작해 보세요.</p><a class="btn" href="#/ads">광고 보기</a></div>
    <template v-else>
      <table :class="{ stale: loading }">
        <thead><tr><th scope="col">{{ UNITS[shown].slice(0, -1) }}</th><th scope="col">내보낸 횟수</th><th scope="col">화면에서 본 횟수</th><th scope="col">본 사람</th><th scope="col">클릭</th><th scope="col">클릭률</th><th scope="col">광고비</th><th scope="col">클릭당 비용</th></tr></thead>
        <tbody>
          <tr v-for="item in items" :key="item.id ?? item.date">
            <th scope="row"><a v-if="shown === 'campaign'" :href="'#/ads/' + item.id"><AdThumb :src="item.image_url || ''" :name="item.name" /><span><strong>{{ item.name }}</strong><small>{{ STATES[item.state].label }}</small></span></a><div v-else class="plain"><AdThumb v-if="shown === 'creative'" :src="item.image_url || ''" :name="item.name" /><strong>{{ item.date ? dayText(item.date) : item.name }}</strong></div></th>
            <td data-label="내보낸 횟수">{{ countText(item.served) }}</td>
            <td data-label="화면에서 본 횟수">{{ countText(item.results?.viewable) }}</td>
            <td data-label="본 사람">{{ countText(item.results?.reach) }}</td>
            <td data-label="클릭">{{ countText(item.results?.clicks) }}</td>
            <td data-label="클릭률">{{ clickRate(item.results) }}</td>
            <td data-label="광고비">{{ wonText(item.spend) }}</td>
            <td data-label="클릭당 비용">{{ wonText(item.avg_cpc) }}</td>
          </tr>
        </tbody>
      </table>
      <p class="sub note">클릭률은 화면에서 본 횟수 가운데 클릭한 비율이에요.<template v-if="waiting"> '-'는 아직 집계되지 않은 숫자예요.</template><template v-if="total > items.length"> 많이 내보낸 {{ items.length }}개만 보여 줘요.</template></p>
    </template>
    <article v-if="analysis" class="insights">
      <h2>소재별 전환 · 실제 회원</h2>
      <p v-if="until === today" class="sub">오늘은 제외하고 선택 기간 중 어제까지의 자료를 봅니다.</p>
      <p class="sub">송출일 기준으로 유효 클릭 후 7일 이내 팔로우와 좋아요를 계산합니다. 가상 회원과 구분할 수 없는 기록은 제외합니다.</p>
      <p v-if="analysis.state === 'unconfigured'">전환 자료가 연결되지 않았어요.</p>
      <p v-else-if="analysis.state === 'unavailable'">전환 자료를 읽지 못했어요.</p>
      <p v-else-if="analysis.state === 'missing'">아직 집계된 날짜가 없어요.</p>
      <template v-else>
        <p v-if="analysis.missing_days.length" class="alert">{{ analysis.missing_days.length }}일 미집계 · 집계된 날짜의 결과만 표시합니다.</p>
        <p v-if="!analysis.items.length">집계된 날짜에 해당하는 실제 회원 성과가 없어요.</p>
        <div v-for="row in analysis.items" :key="row.creative_id" class="insight">
          <strong>소재 #{{ row.creative_id }} · {{ row.final ? '확정' : '집계 중' }}</strong>
          <p>유효 노출 {{ countText(row.viewable) }}회 · 유효 클릭 {{ countText(row.clicks) }}회 · 전환 {{ countText(row.conversions) }}건</p>
          <p>전환율 {{ row.cvr == null ? '—' : row.cvr + '%' }} · 전환당 가상 비용 {{ wonText(row.cpa) }}</p>
          <p v-if="row.fatigue?.review">네 번째 이후 유효 노출률이 첫 노출보다 {{ row.fatigue.drop_pct }}% 낮아요. 소재 교체를 검토해 보세요.</p>
        </div>
      </template>
    </article>
  </section>
</template>
<style scoped>
.insights { margin-top: 32px; }
.insight { padding: 16px 0; border-top: 1px solid var(--line); }
.insight p { margin: 6px 0; }
.filters { display: flex; flex-wrap: wrap; align-items: center; gap: 12px 20px; margin: 20px 0 24px; }
.period { display: flex; gap: 4px; padding: 4px; border-radius: 10px; background: var(--soft); }
.period button { min-height: 36px; padding: 0 16px; border-radius: 7px; font-weight: 500; }
.period [aria-pressed=true] { background: white; font-weight: 700; }
.dates { display: flex; align-items: center; gap: 8px; }
.dates input { min-height: 44px; min-width: 0; padding: 0 12px; border: 1px solid var(--line); border-radius: 8px; background: white; }
.loading { height: 260px; }
table { width: 100%; table-layout: fixed; border-collapse: collapse; font-variant-numeric: tabular-nums; transition: opacity .15s ease; }
.stale { opacity: .5; }
thead th { padding: 10px 8px; word-break: keep-all; color: var(--muted); font-size: 13px; font-weight: 500; text-align: right; border-bottom: 1px solid var(--line); }
thead th:first-child { width: 30%; padding-left: 0; text-align: left; }
thead th:nth-child(3) { width: 13%; }
thead th:last-child, td:last-child { padding-right: 0; }
tbody th { padding: 12px 8px 12px 0; text-align: left; font-weight: 400; }
tbody tr { border-bottom: 1px solid var(--soft); }
td { padding: 12px 8px; text-align: right; font-size: 15px; }
select.pick { width: auto; }
th a, .plain { display: flex; align-items: center; gap: 14px; }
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

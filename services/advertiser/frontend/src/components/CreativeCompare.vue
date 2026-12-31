<script setup>
import { computed, ref, watch } from 'vue'
import { insights } from '../api'
import { AUDIENCES, clearWinner, countText, creativeName, dayRows, dayText, judge, lastDays, missingDays, nextDay, pickPair, settleText, wonText } from '../campaign'
import AdThumb from './AdThumb.vue'
import DayBars from './DayBars.vue'
import { useTask } from '../task'

// 고른 두 소재를 나란히 놓는다. 어느 회원의 자료인지는 응답의 audience를 그대로 따른다.
const props = defineProps({ from: { type: String, required: true }, until: { type: String, required: true } })
const emit = defineEmits(['expired'])
const today = lastDays(1).until
const until = computed(() => props.until < today ? props.until : today)
// 오늘 자료가 아직 없으면 서버가 어제까지만 센다. through가 없는 옛 응답도 어제까지다.
const last = computed(() => data.value?.through ?? (until.value < today ? until.value : lastDays(2).from))
const wanted = ref('')
const data = ref(null)
const days = ref([])
const pair = ref([])
const { busy, error, run } = useTask(emit, () => '소재 비교 자료를 읽지 못했어요.')
const load = () => run(async current => {
  if (!props.from || !props.until || props.from > props.until) return
  if (props.from > until.value) { data.value = { state: 'missing' }; return }
  const query = { from: props.from, to: nextDay(until.value), audience: wanted.value }
  // 날짜별 막대는 곁들이는 자료라, 읽지 못하면 막대만 빼고 보여 준다.
  const [result, daily] = await Promise.all([insights({ ...query, group_by: 'creative' }), insights({ ...query, group_by: 'day' }).catch(() => null)])
  if (!current()) return
  data.value = result
  days.value = daily?.group_by === 'day' && daily.items.length ? dayRows(daily, props.from, last.value) : []
  pair.value = pickPair(result.items ?? [], pair.value)
})
watch(() => [props.from, props.until, wanted.value], load, { immediate: true })

const items = computed(() => data.value?.items ?? [])
const sides = computed(() => pair.value.map(id => items.value.find(row => row.creative_id === id)).filter(Boolean))
const missing = computed(() => missingDays(data.value))
const settle = computed(() => settleText({ ...data.value, items: sides.value }, last.value))
// audience가 없는 옛 응답은 실제 회원만 센 것이다.
const audience = computed(() => data.value?.audience ?? 'real')
// 지금 보는 회원의 자료가 없을 때, 다른 쪽에는 있는지 알려 준다.
const elsewhere = computed(() => data.value?.other_has_data ? ` ${AUDIENCES[audience.value === 'real' ? 'virtual' : 'real']} 자료는 있어요.` : '')
const verdict = computed(() => judge(...sides.value))
const others = computed(() => items.value.filter(row => row.fatigue?.review && !pair.value.includes(row.creative_id)))
const bars = computed(() => sides.value.some(row => row.follows != null)
  ? { clicks: '클릭', follows: '팔로우', likes: '좋아요' } : { clicks: '클릭', conversions: '팔로우나 좋아요' })
const once = (part, whole) => part ? `클릭 ${Math.round(whole / part)}번에 한 번꼴` : '아직 없어요'
const totals = computed(() => {
  const all = data.value?.total
  return all && [
    ['클릭', countText(all.clicks), all.spend != null && all.clicks ? `한 번에 가상 ${wonText(all.spend / all.clicks)}` : '광고를 누른 횟수'],
    ['팔로우', countText(all.follows), once(all.follows, all.clicks)],
    ['좋아요', countText(all.likes), once(all.likes, all.clicks)],
    ['가상 광고비', all.spend == null ? '기록 없음' : wonText(all.spend), '실제로 결제되지 않아요'],
  ]
})
const again = row => (row.repeat_clicks ?? 0) + (row.duplicate_clicks ?? 0)
const width = (row, key) => (row[key] || 0) / Math.max(1, ...sides.value.map(side => side[key] || 0)) * 100 + '%'
const won = (row, key) => sides.value.length === 2 && clearWinner(...sides.value, key) === row
</script>
<template>
  <article class="compare" :aria-busy="busy">
    <header>
      <div><h2>어느 소재가 더 나을까요?</h2><p class="sub">광고를 누른 회원이 7일 안에 팔로우나 좋아요를 했는지 봐요. 오늘 것은 낮에 3시간마다 더해요.</p></div>
      <div v-if="data?.audience" class="period" role="group" aria-label="누구의 자료를 볼까요">
        <button v-for="(label, key) in AUDIENCES" :key="key" :aria-pressed="audience === key" @click="wanted = key">{{ label }}</button>
      </div>
    </header>
    <div v-if="error || data?.state === 'unavailable'" class="alert retry" role="alert">{{ error || '소재 비교 자료를 읽지 못했어요.' }} <button class="btn line" @click="load">다시 시도</button></div>
    <div v-else-if="!data" class="skeleton loading" role="status" aria-label="소재 비교를 불러오는 중"></div>
    <p v-else-if="data.state === 'unconfigured'" class="quiet">소재 비교는 준비하고 있어요. 아래 숫자는 그대로 볼 수 있어요.</p>
    <p v-else-if="data.state === 'missing'" class="quiet">이 기간에는 아직 집계된 자료가 없어요. {{ data.since ? `자료는 ${dayText(data.since)}부터 있어요.` : '오늘 것은 낮에 3시간마다 집계해요.' }}{{ elsewhere }}</p>
    <p v-else-if="!sides.length" class="quiet">이 기간에 {{ AUDIENCES[audience] }}에게 나간 광고가 없어요.{{ elsewhere }}</p>
    <div v-else :class="{ stale: busy }">
      <p class="who"><strong>{{ AUDIENCES[audience] }}</strong> <span class="sub">{{ dayText(data.since > from ? data.since : from) }}부터 {{ dayText(last) }}까지</span></p>
      <ul v-if="totals" class="totals num"><li v-for="[label, value, hint] in totals" :key="label"><span class="sub">{{ label }}</span><strong>{{ value }}</strong><small>{{ hint }}</small></li></ul>
      <section class="box">
      <p v-if="verdict" class="verdict">{{ settle && !verdict.early ? '지금까지는 ' : '' }}{{ verdict.text }}</p>
      <p v-else-if="sides.length === 1" class="sub">소재가 하나뿐이에요. 하나 더 만들면 나란히 견줄 수 있어요.</p>
      <p v-if="settle" class="notice"><b>집계 중</b> {{ settle }}</p>
      <p v-if="missing.length" class="notice"><b>빠진 날</b> {{ missing.map(dayText).slice(0, 5).join(', ') }}{{ missing.length > 5 ? ` 등 ${missing.length}일` : '' }} 자료가 없어 실제보다 적게 보여요.</p>
      <table class="num">
        <thead>
          <tr>
            <td></td>
            <th v-for="(row, index) in sides" :key="index" scope="col">
              <div class="creative">
                <AdThumb :src="row.image_url || ''" :name="creativeName(row)" />
                <div><strong>{{ creativeName(row) }}</strong><span v-if="row.fatigue?.review" class="st no">소재를 바꿀 때</span></div>
              </div>
              <select v-if="items.length > 2" v-model="pair[index]" class="pick" :aria-label="(index ? '오른쪽' : '왼쪽') + '에 놓을 소재'">
                <option v-for="item in items" :key="item.creative_id" :value="item.creative_id" :disabled="item !== row && pair.includes(item.creative_id)">{{ creativeName(item) }}{{ item.fatigue?.review ? ' (바꿀 때)' : '' }}</option>
              </select>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(label, key) in bars" :key="key">
            <th scope="row">{{ label }}</th>
            <td v-for="(row, index) in sides" :key="index" :class="{ won: won(row, key) }">
              <b>{{ countText(row[key]) }}</b><em v-if="won(row, key)">더 많아요</em>
              <span class="bar" aria-hidden="true"><i :style="{ width: width(row, key) }"></i></span>
            </td>
          </tr>
          <tr><th scope="row">누른 뒤 반응한 비율<small>클릭 가운데 팔로우나 좋아요로 이어진 비율</small></th><td v-for="(row, index) in sides" :key="index">{{ row.cvr == null ? '-' : row.cvr + '%' }}</td></tr>
          <tr><th scope="row">가상 광고비</th><td v-for="(row, index) in sides" :key="index">{{ row.spend == null ? '기록 없음' : wonText(row.spend) }}</td></tr>
          <tr><th scope="row">반응 한 번에 든 가상 광고비</th><td v-for="(row, index) in sides" :key="index">{{ wonText(row.cpa) }}</td></tr>
          <tr v-if="sides.some(row => row.invalid_clicks)">
            <th scope="row">광고비에서 뺀 클릭<small>같은 회원이 짧은 사이에 거듭 누른 클릭은 광고비를 받지 않아요</small></th>
            <td v-for="(row, index) in sides" :key="index">{{ countText(row.invalid_clicks) }}회<small v-if="again(row)">거듭 누름 {{ countText(again(row)) }}회</small></td>
          </tr>
          <tr class="next">
            <th scope="row">다음에 할 일</th>
            <td v-for="(row, index) in sides" :key="index">
              <p v-if="row.fatigue?.review">네 번째 보일 때부터 제대로 본 비율이 {{ row.fatigue.drop_pct }}% 낮아졌어요. 사진이나 문구를 바꿔 보세요.</p>
              <p v-else-if="row.fatigue === null" class="sub">소재를 바꿀 때인지 판단하기엔 자료가 모자라요.</p>
              <p v-if="row.campaign_id" class="actions">
                <a class="btn" :class="{ pri: row.fatigue?.review }" :href="`#/ads/${row.campaign_id}/creative/${row.creative_id}`" :aria-label="creativeName(row) + ' 소재 고치기'">소재 고치기</a>
                <a class="btn" :class="{ pri: !row.fatigue?.review && row.final && won(row, 'follows') }" :href="`#/ads/${row.campaign_id}/budget`" :aria-label="creativeName(row) + ' 예산 고치기'">예산 고치기</a>
              </p>
              <a v-else class="btn" href="#/ads">광고 목록</a>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-if="others.length" class="sub">여기 없는 소재 가운데 {{ others.map(creativeName).slice(0, 3).join(', ') }}{{ others.length > 3 ? ` 등 ${others.length}개` : '' }}도 바꿀 때예요.</p>
      <p class="sub">팔로우와 좋아요를 둘 다 했으면 먼저 한 것 하나만 세요. 금액은 모두 가상 금액이라 실제로 결제되지 않아요.</p>
      </section>
      <DayBars v-if="days.length" :days="days" />
    </div>
  </article>
</template>
<style scoped>
.compare { margin-bottom: 48px; }
header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px 20px; margin-bottom: 16px; }
h2 { font-size: 18px; }
.quiet { padding: 16px; border-radius: 8px; background: #f5f5f5; }
.retry { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; }
.retry .btn { color: black; }
.loading { height: 420px; }
section.box { display: grid; gap: 12px; margin-bottom: 24px; }
.totals { display: flex; margin: 16px -24px 28px; }
.totals li { flex: 1; padding: 0 24px; }
.totals li + li { border-left: 1px solid var(--soft); }
.totals strong { display: block; font-size: 28px; line-height: 1.3; letter-spacing: -.8px; }
.stale { opacity: .5; }
.who strong { margin-right: 6px; }
.verdict { font-size: 22px; font-weight: 700; line-height: 1.4; letter-spacing: -.4px; }
table { width: 100%; table-layout: fixed; border-collapse: collapse; }
thead td { width: 27%; }
th, td { padding: 14px 24px 14px 0; text-align: left; vertical-align: top; font-weight: 400; }
tr > :last-child { padding-right: 0; }
tbody tr { border-top: 1px solid var(--soft); }
td { font-size: 16px; font-weight: 700; }
small { display: block; color: var(--muted); font-size: 13px; font-weight: 400; }
.creative { --size: 88px; display: flex; align-items: center; gap: 12px; }
.creative > div { min-width: 0; }
.creative strong, .creative .st { display: flex; }
th .pick { margin-top: 10px; }
td b { font-size: 26px; line-height: 1.2; }
em { margin-left: 8px; color: var(--blue-dark); font-style: normal; font-size: 13px; }
.bar { display: block; height: 10px; margin-top: 6px; border-radius: 0 4px 4px 0; background: var(--soft); overflow: hidden; }
.bar i { display: block; height: 100%; border-radius: 0 4px 4px 0; background: #9a9a9a; }
.won .bar i { background: var(--blue); }
.next td { font-size: 14px; font-weight: 400; }
.actions { display: flex; flex-wrap: wrap; gap: 8px; }
p + .actions { margin-top: 10px; }
@media (max-width: 860px) {
  section.box { padding: 16px; }
  .totals { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px 0; margin-inline: -16px; }
  .totals li { padding: 0 16px; }
  .totals li:nth-child(3) { border-left: 0; }
  .totals strong { font-size: 24px; }
  .verdict { font-size: 19px; }
  table, thead, tbody { display: block; }
  tr { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px 16px; padding: 12px 0; }
  thead td { display: none; }
  th, td { padding: 0; }
  th[scope=row] { grid-column: 1 / -1; color: var(--muted); font-size: 13px; }
  .creative { align-items: flex-start; flex-direction: column; gap: 8px; }
  .actions { flex-direction: column; }
}
</style>

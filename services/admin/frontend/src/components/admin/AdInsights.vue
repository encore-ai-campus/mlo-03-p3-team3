<script setup>
import { computed, ref, watch } from 'vue'
import { useResource } from '../../api/admin/resource'
import { AD_UNITS, childLevel, freshness, isTired, missingDays, pendingText, reportRange, rowName, settleText, sortRows, tiredText } from '../../views/admin/ads'
import { when } from '../../views/admin/format'
import { display } from '../../views/admin/numbers'
import LiveBadge from './LiveBadge.vue'
import ListPager from './ListPager.vue'
import MetricCards from './MetricCards.vue'
import RequestStatus from './RequestStatus.vue'
import SeriesPanel from './SeriesPanel.vue'

const props = defineProps({ days: Number, revision: Number })
const level = defineModel('level', { type: String, required: true })
const AUDIENCES = { real: '실제 회원', virtual: '가상 회원(시뮬레이션)', unknown: '구분 불가' }
const audience = ref('real')
// 지나온 위 단계. 마지막 항목의 번호로 거른다.
const trail = ref([])
const period = computed(() => new URLSearchParams(reportRange(props.days)))
const results = computed(() => new URLSearchParams(reportRange(props.days, Date.now(), true)))
const overview = useResource(() => 'admin/ads/health?' + period.value, () => props.revision)
const { data, busy, error, reload } = useResource(() => {
  const parent = trail.value.at(-1)
  return 'admin/ads/reports/mart?' + results.value + '&level=' + level.value + '&audience=' + audience.value + (parent ? '&parent_id=' + parent.id : '')
}, () => props.revision)

const jobs = { ad_performance: '전체 성과', ad_mart: '회원 구분 성과' }
const states = { missing: '미집계', running: '진행 중', success: '완료', failed: '실패', error: '오류', pass: '통과', fail: '불일치' }
const checks = { 'DQ-S05': '원장 잔액', 'DQ-S06': '클릭 과금', 'DQ-S09': '노출별 금액', 'DQ-U05': '노출 중복' }
const utc = value => value.endsWith('Z') ? value : value + 'Z'
const stamp = value => value ? when(utc(value)) : '—'
const fresh = job => job.days[0].status === 'success' && job.days[0].ended_at ? Date.parse(utc(job.days[0].ended_at)) : 0

const total = computed(() => data.value?.total)
const missing = computed(() => missingDays(data.value))
const cards = computed(() => [
  { name: '유효 클릭', value: total.value.clicks, unit: '건', hint: `무효 ${display(total.value.invalid)} · 그중 거듭 누름 ${display(total.value.repeated + (total.value.duplicated ?? 0))}` },
  { name: '전환', value: total.value.conversions, unit: '건', hint: `팔로우 ${display(total.value.follows)} · 좋아요 ${display(total.value.likes)}` },
  { name: '광고비(가상)', value: total.value.spend, unit: '원', hint: total.value.spend == null ? 'CPM이 섞여 금액 기록 없음' : '무효 클릭 제외' },
  { name: '전환당 비용(가상)', value: total.value.cpa, unit: '원', hint: `전환율 ${display(total.value.cvr)}${total.value.cvr == null ? '' : '%'}` },
])
const SERIES = { clicks: ['유효 클릭', '건'], follows: ['팔로우', '건'], likes: ['좋아요', '건'], conversions: ['전환', '건'], spend: ['광고비(가상)', '원'] }
const series = ref('clicks')
// 빠진 날은 0이 아니라 값이 없는 막대로 남긴다.
const trend = computed(() => [...(data.value?.daily ?? []), ...missing.value.map(date => ({ date }))]
  .sort((a, b) => a.date.localeCompare(b.date))
  .map(day => ({ label: day.date, value: day[series.value], provisional: day.final === false })))

// 처음에는 판단에 쓰는 열만 보이고, 나머지는 묶음을 바꿔 본다.
const VIEWS = {
  result: ['성과', { clicks: '유효 클릭', follows: '팔로우', likes: '좋아요', cvr: '전환율(%)', spend: '광고비(가상, 원)', fatigue_drop: '소재 교체' }],
  cost: ['비용', { conversions: '전환', spend: '광고비(가상, 원)', cpa: '전환당 비용(가상, 원)', net_charges: '광고비를 받은 클릭', cpc: '클릭당 비용(가상, 원)' }],
  reach: ['노출', { served: '내보냄', exposed: '화면에 나옴', viewable: '유효 노출', reach: '본 회원', frequency: '회원당 횟수', ctr: '클릭률(%)', fatigue_drop: '반복 노출 하락(%)', match_rate: '관심사 일치(%)', hide_rate: '숨김(%)' }],
  clicks: ['클릭 점검', { recorded_clicks: '전체 클릭', clicks: '유효', invalid: '무효', repeated: '반복', duplicated: '같은 노출 중복', reversed: '과금 취소' }],
}
const view = ref('result')
const columns = computed(() => VIEWS[view.value][1])
const order = ref({ key: 'clicks', down: true })
const word = ref('')
const page = ref(1)
const SIZE = 20
const found = computed(() => sortRows(data.value?.rows ?? [], AD_UNITS[level.value], word.value, order.value))
const shown = computed(() => found.value.slice((page.value - 1) * SIZE, page.value * SIZE))
watch([found, view], () => { page.value = 1 })
watch(view, () => { order.value = { key: Object.keys(columns.value)[0], down: true } })
function sort(key) {
  order.value = { key, down: order.value.key === key ? !order.value.down : key !== 'name' }
}
const arrow = key => order.value.key !== key ? '' : order.value.down ? ' ↓' : ' ↑'
const direction = key => order.value.key !== key ? undefined : order.value.down ? 'descending' : 'ascending'

// 서버가 위 단계 거르기를 지원할 때만(응답에 parent가 있을 때) 내려간다.
const next = computed(() => data.value && 'parent' in data.value ? childLevel(level.value) : null)
let moving = false
function move(target, path) {
  moving = target !== level.value
  trail.value = path
  word.value = ''
  level.value = target
}
const down = row => move(next.value, [...trail.value, { level: level.value, id: row.id, name: rowName(AD_UNITS[level.value], row) }])
// 위의 집계 단위를 직접 바꾸면 전체에서 다시 본다.
watch(level, () => {
  if (!moving) trail.value = []
  moving = false
}, { flush: 'sync' })
</script>

<template>
  <article class="panel stack">
    <RequestStatus :busy="overview.busy.value" :error="overview.error.value" @retry="overview.reload" />
    <template v-if="overview.data.value">
      <p v-if="overview.data.value.state === 'unavailable'"><span class="tag warn">확인 불가</span> 집계 실행 이력을 읽지 못했습니다.</p>
      <template v-else>
        <div class="tools">
          <span v-for="job in overview.data.value.jobs" :key="job.job" class="tools state">
            <b>{{ jobs[job.job] }}</b><LiveBadge v-if="job.job === 'ad_mart' && fresh(job)" :since="fresh(job)" /><span v-else class="tag" :class="freshness(job).tone">{{ freshness(job).label }}</span><small>{{ freshness(job).text }}</small>
          </span>
        </div>
        <div v-if="overview.data.value.checks" class="tools">
          <b>품질 검사</b>
          <span v-for="check in overview.data.value.checks" :key="check.check_id" class="tag" :class="check.status === 'pass' ? 'ok' : 'warn'">{{ checks[check.check_id] }} {{ states[check.status] || check.status }}</span>
          <small>{{ overview.data.value.through }} 기준</small>
        </div>
        <p v-else><span class="tag warn">확인 불가</span> 품질 검사 결과를 읽지 못했습니다.</p>
        <details>
          <summary>날짜별 실행 보기</summary>
          <div class="split days">
            <div v-for="job in overview.data.value.jobs" :key="job.job"><b>{{ jobs[job.job] }}</b>
              <p v-for="day in job.days" :key="day.partition_dt">{{ day.partition_dt }} · {{ states[day.status] || day.status }}{{ day.is_backfill ? ' · 재처리' : '' }} {{ stamp(day.ended_at || day.started_at) }}</p>
            </div>
          </div>
        </details>
      </template>
    </template>
  </article>

  <div class="line">
    <h2>광고 성과 <span class="tag" :class="{ warn: audience !== 'real' }">{{ AUDIENCES[audience] }}</span></h2>
    <div class="segment" role="group" aria-label="회원 구분"><button v-for="(title, key) in AUDIENCES" :key="key" :aria-pressed="audience === key" @click="audience = key">{{ title }}</button></div>
  </div>
  <div v-if="trail.length" class="tools" role="navigation" aria-label="위 단계">
    <button @click="move(trail[0].level, [])">{{ AD_UNITS[trail[0].level] }} 전체</button>
    <template v-for="(step, index) in trail" :key="step.level">
      <span aria-hidden="true">›</span>
      <button v-if="index < trail.length - 1" @click="move(trail[index + 1].level, trail.slice(0, index + 1))">{{ step.name }}</button>
      <b v-else aria-current="page">{{ step.name }}의 {{ AD_UNITS[level] }}</b>
    </template>
  </div>
  <RequestStatus :busy="busy" :error="error" @retry="reload" />
  <template v-if="data">
    <div v-if="data.state === 'unavailable'" class="panel line" role="alert">광고 성과 자료를 읽지 못했습니다. <button @click="reload">다시 시도</button></div>
    <p v-else-if="data.state === 'unconfigured'" class="panel"><span class="tag warn">연결 전</span> 회원 구분 성과 자료가 아직 연결되지 않았습니다. 아래 전체 성과는 볼 수 있습니다.</p>
    <p v-else-if="data.state === 'missing'" class="panel"><span class="tag warn">집계 전</span> 이 기간은 아직 집계되지 않았습니다. 0건이라는 뜻이 아닙니다.<template v-if="data.since"> 자료는 {{ data.since }}부터 있습니다.</template></p>
    <template v-else>
      <p v-if="missing.length" class="panel"><span class="tag warn">수집 늦음</span> {{ missing.length }}일이 집계되지 않아 실제보다 적게 보입니다. {{ missing.join(', ') }}</p>
      <p v-if="!total?.served" class="panel"><span class="tag">0건</span> 집계된 날짜에 {{ AUDIENCES[audience] }}에게 나간 광고가 없습니다.</p>
      <template v-else>
        <MetricCards :items="cards" />
        <small>{{ settleText(data) }}<template v-if="data.since"> · 자료는 {{ data.since }}부터 있습니다</template><template v-if="data.through"> · {{ data.through }}까지 셌고, 오늘은 낮에 3시간마다 더합니다</template> · 전환은 유효 클릭 후 7일 이내의 팔로우나 좋아요이며, 둘 다 하면 먼저 한 것만 셉니다. 금액은 모두 가상 금액입니다.</small>
        <SeriesPanel v-if="data.daily" :title="'날짜별 ' + SERIES[series][0]" :unit="SERIES[series][1]" :rows="trend" :compare="false">
          <small v-if="pendingText(trend, missing.length)">{{ pendingText(trend, missing.length) }}</small>
          <div class="segment" role="group" aria-label="추이 지표"><button v-for="([title], key) in SERIES" :key="key" :aria-pressed="series === key" @click="series = key">{{ title }}</button></div>
        </SeriesPanel>
        <article class="panel stack">
          <div class="line">
            <h2>{{ AD_UNITS[level] }}별 상세</h2>
            <div class="tools">
              <div class="segment" role="group" aria-label="표에 볼 항목"><button v-for="([title], key) in VIEWS" :key="key" :aria-pressed="view === key" @click="view = key">{{ title }}</button></div>
              <input v-model.trim="word" type="search" :placeholder="AD_UNITS[level] + ' 이름이나 번호'" :aria-label="AD_UNITS[level] + ' 이름이나 번호 검색'">
            </div>
          </div>
          <p v-if="!found.length" class="muted">검색 결과가 없습니다.</p>
          <div v-else class="scroll" tabindex="0" role="region" aria-label="광고 성과 상세 표">
            <table>
              <thead><tr>
                <th class="name" :aria-sort="direction('name')"><button @click="sort('name')">{{ AD_UNITS[level] }}{{ arrow('name') }}</button></th>
                <th v-for="(title, key) in columns" :key="key" class="number" :aria-sort="direction(key)"><button @click="sort(key)">{{ title }}{{ arrow(key) }}</button></th>
                <th v-if="view === 'result'">전환 상태</th>
              </tr></thead>
              <tbody>
                <tr v-for="row in shown" :key="row.id ?? 'unknown'">
                  <td class="name">
                    <button v-if="next && row.id != null" class="down" :title="AD_UNITS[next] + ' 보기'" @click="down(row)">{{ rowName(AD_UNITS[level], row) }} ›</button><template v-else>{{ rowName(AD_UNITS[level], row) }}</template>
                    <small>{{ row.name && row.id != null ? '#' + row.id : '' }}</small>
                  </td>
                  <td v-for="(title, key) in columns" :key="key" class="number"><span v-if="view === 'result' && key === 'fatigue_drop'" :class="isTired(row) ? 'tag warn' : 'muted'">{{ tiredText(row) }}</span><template v-else>{{ display(row[key]) }}</template></td>
                  <td v-if="view === 'result'">{{ row.final ? '확정' : '집계 중' }}</td>
                </tr>
              </tbody>
              <tfoot v-if="!word"><tr>
                <th class="name" scope="row">합계</th>
                <td v-for="(title, key) in columns" :key="key" class="number">{{ view === 'result' && key === 'fatigue_drop' ? '' : display(total[key]) }}</td>
                <td v-if="view === 'result'">{{ total.final ? '확정' : '집계 중' }}</td>
              </tr></tfoot>
            </table>
          </div>
          <ListPager v-if="found.length > SIZE" v-model="page" :total="found.length" :size="SIZE" />
          <small v-if="view === 'result'">소재 교체는 같은 회원에게 네 번째 보일 때부터 유효 노출률이 30% 넘게 떨어지면 '바꿀 때'입니다. 자료가 모자라면 '판단 전'으로 둡니다.</small>
          <small v-else-if="view === 'reach'">반복 노출 하락은 하루 첫 노출과 네 번째 이후의 유효 노출률 차이입니다. 두 구간 모두 50건 이상일 때만 계산합니다.</small>
          <small v-else-if="view === 'cost'">모두 가상 금액입니다. 무효 클릭에는 광고비를 받지 않습니다.</small>
          <small v-else>반복은 같은 회원이 30초 안에 같은 소재를 다시 누른 클릭입니다. 무효 클릭은 유효 클릭과 금액에서 빠집니다.</small>
        </article>
      </template>
    </template>
  </template>
</template>

<style scoped>
summary { cursor: pointer; color: var(--accent); }
.state { gap: 8px; }
.days { grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr)); margin-top: 12px; }
th, td { padding-inline: 9px; }
td { height: 40px; padding-block: 5px; }
tfoot > tr > * { border-top: 1px solid var(--line); border-bottom: 0; font-weight: 700; }
tfoot .name { background: white; color: inherit; font-size: 14px; }
th button { padding: 0; border: 0; background: none; font-size: 13px; }
.name { position: sticky; left: 0; min-width: 190px; max-width: 280px; background: white; white-space: normal; overflow-wrap: anywhere; }
thead .name { background: #f7f8fa; white-space: nowrap; }
.down { padding: 0; border: 0; background: none; color: var(--accent); text-align: left; }
input[type=search] { width: 200px; }
@media (max-width: 850px) {
  .name { min-width: 130px; max-width: 150px; }
  input[type=search] { width: 100%; }
}
</style>

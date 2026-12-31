<script setup>
import ConsoleIcon from '../../../components/admin/ConsoleIcon.vue'
import { computed, inject, ref } from 'vue'
import { useResource } from '../../../api/admin/resource'
import RequestStatus from '../../../components/admin/RequestStatus.vue'
import AdInsights from '../../../components/admin/AdInsights.vue'
import { AD_UNITS as units, reportRange } from '../ads'
import { when } from '../format'
defineOptions({ name: 'ConsoleAdReports' })
const role = inject('consoleRole', null)
const days = ref(7)
const level = ref('advertiser')
const revision = ref(0)
const query = computed(() => new URLSearchParams({ ...reportRange(days.value), level: level.value }))
const { data, error, busy, reload } = useResource(() => 'admin/ads/reports?' + query.value)
const number = value => value == null ? '—' : value.toLocaleString('ko-KR')
const percent = value => value == null ? '—' : value.toLocaleString('ko-KR') + '%'
const columns = [
  ['내보냄', row => number(row.served)], ['유효 노출', row => number(row.viewable)],
  ['유효 노출률', row => percent(row.viewable_pct)], ['도달', row => number(row.reach)],
  ['빈도', row => number(row.frequency)], ['클릭', row => number(row.clicks)],
  ['CTR', row => percent(row.ctr_pct)], ['무효 클릭', row => number(row.invalid_clicks)],
  ['이전 CTR', row => percent(row.previous?.ctr_pct)], ['이전 클릭', row => number(row.previous?.clicks)],
  ['계산 CPC(원)', row => number(row.cpc)], ['계산 CPM(원)', row => number(row.cpm)],
  ['노출 시간 중앙값(ms)', row => number(row.dwell_p50_ms)],
]
const missing = computed(() => data.value?.freshness.missing_days ?? [])
</script>
<template>
  <section class="stack">
    <div class="tools">
      <div class="segment" role="group" aria-label="조회 기간"><button v-for="n in [7, 30]" :key="n" :aria-pressed="days === n" @click="days = n">어제까지 {{ n }}일</button></div>
      <select v-model="level" aria-label="집계 단위"><option v-for="(title, key) in units" :key="key" :value="key">{{ title }}별</option></select>
      <button class="with-icon" @click="reload(); revision++"><ConsoleIcon name="refresh" />새로고침</button>
    </div>
    <AdInsights v-model:level="level" :days="days" :revision="revision" />
    <details class="stack simple">
    <summary>간단 집계 보기 · 실제 회원과 가상 회원을 합친 숫자</summary>
    <div class="line">
      <small>위 광고 성과는 회원을 나누고 팔로우와 좋아요까지 셉니다. 이 표는 회원을 나누지 않은 노출과 클릭만 있어 숫자가 다릅니다.</small>
      <a v-if="role === 'admin' && data?.rows.length" download class="with-icon" :href="'/api/admin/ads/reports/export?' + query"><ConsoleIcon name="download" />간단 집계 CSV</a>
    </div>
    <small>비용은 단가로 계산한 값입니다. 실제 가상 거래는 광고비 메뉴에서 확인하세요.</small>
    <RequestStatus :busy="busy" :error="error" @retry="reload" />
    <template v-if="data">
      <p v-if="missing.length" class="panel warn">{{ days }}일 중 {{ missing.length }}일이 아직 집계되지 않아 실제보다 적게 보일 수 있습니다.</p>
      <article class="panel stack">
        <p v-if="!data.rows.length" class="muted">이 기간에 집계된 광고 성과가 없습니다.</p>
        <div v-else class="scroll" tabindex="0" role="region" aria-label="광고 성과 표"><table>
          <thead><tr><th>{{ units[level] }}</th><th v-for="[title] in columns" :key="title" class="number">{{ title }}</th></tr></thead>
          <tbody><tr v-for="row in data.rows" :key="row.id">
            <td>{{ row.name }}</td><td v-for="[title, show] in columns" :key="title" class="number">{{ show(row) }}</td>
          </tr></tbody>
        </table></div>
        <small>유효 노출은 화면에 충분히 보인 횟수이고, CTR은 유효 노출 대비 클릭입니다. 마지막 집계 {{ when(data.freshness.computed_at) }}</small>
      </article>
    </template>
    </details>
  </section>
</template>
<style scoped>
summary { cursor: pointer; color: var(--accent); font-weight: 500; }
.simple > * + * { margin-top: 18px; }
</style>

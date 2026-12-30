<script setup>
import ConsoleIcon from '../../../components/admin/ConsoleIcon.vue'
import { computed, inject, ref } from 'vue'
import { useResource } from '../../../api/admin/resource'
import RequestStatus from '../../../components/admin/RequestStatus.vue'
import { reportRange } from '../ads'
import { when } from '../format'
defineOptions({ name: 'ConsoleAdReports' })
const role = inject('consoleRole', null)
const days = ref(7)
const level = ref('campaign')
const query = computed(() => new URLSearchParams({ ...reportRange(days.value), level: level.value }))
const { data, error, busy, reload } = useResource(() => 'admin/ads/reports?' + query.value)
const number = value => value == null ? '—' : value.toLocaleString('ko-KR')
const percent = value => value == null ? '—' : value.toLocaleString('ko-KR') + '%'
const columns = [
  ['내보냄', row => number(row.served)], ['유효 노출', row => number(row.viewable)],
  ['유효 노출률', row => percent(row.viewable_pct)], ['도달', row => number(row.reach)],
  ['빈도', row => number(row.frequency)], ['클릭', row => number(row.clicks)],
  ['CTR', row => percent(row.ctr_pct)], ['무효 클릭', row => number(row.invalid_clicks)],
]
const missing = computed(() => data.value?.freshness.missing_days ?? [])
</script>
<template>
  <section class="stack">
    <div class="tools">
      <div class="segment" role="group" aria-label="조회 기간"><button v-for="n in [7, 30]" :key="n" :aria-pressed="days === n" @click="days = n">어제까지 {{ n }}일</button></div>
      <select v-model="level" aria-label="집계 단위"><option value="campaign">캠페인별</option><option value="creative">소재별</option></select>
      <button class="with-icon" @click="reload"><ConsoleIcon name="refresh" />새로고침</button>
      <a v-if="role === 'admin'" download class="with-icon" :href="'/api/admin/ads/reports/export?' + query"><ConsoleIcon name="download" />CSV</a>
    </div>
    <RequestStatus :busy="busy" :error="error" @retry="reload" />
    <template v-if="data">
      <p v-if="missing.length" class="panel warn">{{ days }}일 중 {{ missing.length }}일이 아직 집계되지 않아 실제보다 적게 보일 수 있습니다.</p>
      <article class="panel stack">
        <p v-if="!data.rows.length" class="muted">이 기간에 집계된 광고 성과가 없습니다.</p>
        <div v-else class="scroll" tabindex="0" role="region" aria-label="광고 성과 표"><table>
          <thead><tr><th>{{ level === 'campaign' ? '캠페인' : '소재' }}</th><th v-for="[title] in columns" :key="title" class="number">{{ title }}</th></tr></thead>
          <tbody><tr v-for="row in data.rows" :key="row.id">
            <td>{{ row.name }}</td><td v-for="[title, show] in columns" :key="title" class="number">{{ show(row) }}</td>
          </tr></tbody>
        </table></div>
        <small>유효 노출은 화면에 충분히 보인 횟수이고, CTR은 유효 노출 대비 클릭입니다. 마지막 집계 {{ when(data.freshness.computed_at) }}</small>
      </article>
    </template>
  </section>
</template>
<style scoped>
</style>

<script setup>
import { computed, ref } from 'vue'
import { useResource } from '../../api/admin/resource'
import { missingDays, reportRange, rowName, settleText } from '../../views/admin/ads'
import { when } from '../../views/admin/format'
import RequestStatus from './RequestStatus.vue'

const props = defineProps({ days: Number, level: String, unit: String, revision: Number })
const audience = ref('real')
const period = computed(() => new URLSearchParams(reportRange(props.days)))
const overview = useResource(() => 'admin/ads/health?' + period.value, () => props.revision)
const { data, busy, error, reload } = useResource(() =>
  'admin/ads/reports/mart?' + period.value + '&level=' + props.level + '&audience=' + audience.value,
  () => props.revision)
const jobs = { ad_performance: '기존 성과', ad_mart: 'Spark 광고' }
const states = { missing: '미집계', running: '진행 중', success: '완료', failed: '실패', error: '오류', pass: '통과', fail: '불일치' }
const checks = { 'DQ-S05': '원장 잔액', 'DQ-S06': '클릭 과금', 'DQ-S09': '노출별 금액', 'DQ-U05': '노출 중복' }
const warnings = { unconfigured: '아직 Spark 광고 자료가 연결되지 않았습니다. 아래 기존 성과 리포트는 볼 수 있습니다.', missing: '이 기간에 집계가 끝난 날짜가 없습니다.', unavailable: '광고 자료 조회 실패' }
const format = value => value == null ? '—' : value.toLocaleString('ko-KR')
const columns = {
  clicks: '유효 클릭', follows: '팔로우', likes: '좋아요', conversions: '전환', cvr: 'CVR(%)',
  spend: '귀속 금액(가상 원)', cpa: 'CPA(가상 원)', fatigue_drop: '반복 시 유효 노출률 하락(%)',
  invalid: '무효 클릭', repeated: '반복 클릭', recorded_clicks: '클릭(복구 포함)',
  served: '송출', exposed: '노출', viewable: '유효 노출', reach: '도달', frequency: '빈도', ctr: 'CTR(%)',
  net_charges: '순과금 건수', cpc: 'CPC(가상 원)', match_rate: '관심사 일치율(%)', hide_rate: '숨김률(%)',
}
const total = computed(() => data.value?.total)
const missing = computed(() => data.value ? missingDays(data.value) : [])
const funnel = { served: '송출', viewable: '유효 노출', clicks: '유효 클릭', net_charges: '순과금', conversions: '전환' }
const candidates = computed(() => data.value?.rows?.filter(row => row.invalid || row.review_count) ?? [])
const stamp = value => value ? when(value.endsWith('Z') ? value : value + 'Z') : '—'
</script>

<template>
  <article class="panel stack">
    <h2>집계 상태</h2>
    <RequestStatus :busy="overview.busy.value" :error="overview.error.value" @retry="overview.reload" />
    <template v-if="overview.data.value">
      <p v-if="overview.data.value.state === 'unavailable'" class="warn">실행 이력 조회 실패</p>
      <template v-else>
        <details v-for="job in overview.data.value.jobs" :key="job.job">
          <summary>{{ jobs[job.job] }} · {{ job.days.filter(d => d.status === 'success').length }}/{{ days }}일 완료 · 최근 대상일 {{ states[job.days[0].status] }}</summary>
          <p v-for="day in job.days" :key="day.partition_dt">
            {{ day.partition_dt }} · {{ states[day.status] || day.status }} {{ day.is_backfill ? '· 재처리' : '' }}
            {{ stamp(day.ended_at || day.started_at) }}
          </p>
        </details>
        <div v-if="overview.data.value.checks" class="tools">
          <small>{{ overview.data.value.through }} 품질 검사</small>
          <span v-for="check in overview.data.value.checks" :key="check.check_id" :class="{ warn: ['fail','error'].includes(check.status) }">
            {{ checks[check.check_id] }} · {{ states[check.status] || check.status }}
          </span>
        </div>
        <p v-else>품질 검사 조회 실패</p>
      </template>
    </template>
  </article>
  <article class="panel stack">
    <div class="line">
      <h2>송출일 기준 성과 · Spark</h2>
      <select v-model="audience" aria-label="회원 구분">
        <option value="real">실제 회원</option><option value="virtual">가상 회원</option><option value="unknown">구분 불가</option>
      </select>
    </div>
    <RequestStatus :busy="busy" :error="error" @retry="reload" />
    <template v-if="data">
      <p v-if="warnings[data.state]">{{ warnings[data.state] }}<template v-if="data.since"> 자료는 {{ data.since }}부터 있습니다.</template></p>
      <template v-else>
        <small v-if="data.since">자료는 {{ data.since }}부터 있습니다.</small>
        <details v-if="missing.length" class="warn">
          <summary>{{ missing.length }}일 미집계 · 집계된 날짜만 표시</summary>{{ missing.join(', ') }}
        </details>
        <p v-if="!total">집계된 날짜에 해당 회원 구분의 송출이 없습니다.</p>
        <template v-else>
          <dl class="flow">
            <div v-for="(title, key) in funnel" :key="key"><dt>{{ title }}</dt><dd>{{ format(total[key]) }}</dd></div>
          </dl>
          <small>{{ settleText(data) }} · 전환은 유효 클릭 후 7일 이내에 팔로우나 좋아요를 한 클릭이며, 둘 다 하면 먼저 한 행동으로 한 번만 셉니다. 각 단계는 독립 집계입니다.</small>
          <small>금액은 모두 가상 금액입니다. 무효·반복 클릭은 유효 클릭과 금액에서 빠집니다.</small>
          <div class="scroll" tabindex="0" role="region" aria-label="송출일 기준 광고 성과">
            <table>
              <thead><tr><th>{{ unit }}</th><th>전환 상태</th><th v-for="title in columns" :key="title" class="number">{{ title }}</th></tr></thead>
              <tbody>
                <tr v-for="row in data.rows" :key="row.id ?? 'unknown'">
                  <td class="name">{{ rowName(unit, row) }}<small v-if="row.name && row.id != null">#{{ row.id }}</small></td><td>{{ row.final ? '확정' : '집계 중' }}</td>
                  <td v-for="(title,key) in columns" :key="title" class="number">{{ format(row[key]) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <small>관심사 일치율은 사유가 기록된 {{ format(total.known) }}건 기준입니다. 일반 송출과 대체 송출은 구분되지 않습니다.</small>
          <small>하루 첫 노출과 4회차 이후의 유효 노출률을 비교합니다. 두 구간 모두 50건 이상일 때만 표시합니다.</small>
          <p v-for="row in data.rows.filter(item => item.fatigue_drop > 30)" :key="row.id" class="warn">{{ rowName(unit, row) }} · 반복 노출 시 유효 노출률이 {{ row.fatigue_drop }}% 낮아졌습니다. 소재 교체나 노출 횟수 조정을 검토하세요.</p>
          <details v-if="candidates.length">
            <summary>클릭 검토 후보 {{ candidates.length }}개</summary>
            <p>기간 내 캠페인별로 유효 노출 20회 이상, 유효 클릭률 50% 이상인 회원을 검토 대상으로 표시합니다. 과금은 자동 취소하지 않습니다.</p>
            <p v-for="row in candidates" :key="row.id">{{ rowName(unit, row) }} · 무효 클릭 {{ row.invalid }}건 · 반복 판정 {{ row.repeated }}건 · 취소 {{ row.reversed }}건 · 검토 후보 {{ row.review_count }}명</p>
          </details>
        </template>
      </template>
    </template>
  </article>
</template>

<style scoped>
.flow { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 12px; margin: 0; }
.flow dd { margin: 4px 0 0; font-size: 1.4rem; font-weight: 700; font-variant-numeric: tabular-nums; }
summary { cursor: pointer; }
th { white-space: nowrap; }
.name { min-width: 140px; max-width: 260px; overflow-wrap: anywhere; }
.name small { display: block; }
</style>

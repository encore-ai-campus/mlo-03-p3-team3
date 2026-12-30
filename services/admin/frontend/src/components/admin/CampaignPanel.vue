<script setup>
import { computed, inject, ref } from 'vue'
import { api } from '../../api/admin/session'
import { CAMPAIGN, campaignSteps, stopSteps, targetText, won } from '../../views/admin/ads'
import { tone, when } from '../../views/admin/format'
import AdReview from './AdReview.vue'
import ReasonForm from './ReasonForm.vue'
import ReviewForm from './ReviewForm.vue'

const props = defineProps({ item: { type: Object, required: true } })
const emit = defineEmits(['done'])
const role = inject('consoleRole', null)
const row = ref(props.item)
const notify = inject('notify', () => {})
const error = ref('')
const path = 'admin/ad-campaigns/' + props.item.id
const ready = computed(() => row.value.groups.some(group => group.status === 'active' &&
  group.creatives.some(creative => creative.enabled && creative.review_status === 'approved')))
const steps = computed(() => [
  ...stopSteps(row.value),
  ...(['admin', 'ad_manager'].includes(role?.value) && !row.value.suspended_at ? campaignSteps(row.value.status) : []),
])
const review = (decision, reason) => api(path + '/review', { method: 'PATCH', body: { decision, reason } })
const budgets = computed(() => [
  ['오늘', row.value.today_spend, row.value.daily_budget],
  ['전체', row.value.spend, row.value.total_budget],
].filter(([, spent, limit]) => spent != null && limit > 0))
const change = (step, reason) => api(`${path}/${step}`, { method: 'POST', body: { reason } })
// 소재를 심사한 뒤 바로 캠페인을 심사할 수 있게 목록으로 돌아가지 않는다.
async function refresh(message) {
  notify(message)
  error.value = ''
  try {
    row.value = await api(path)
  } catch (err) {
    error.value = err.message
  }
}
</script>
<template>
  <div class="stack">
    <div><h3>{{ row.name }}</h3><p>{{ row.advertiser_name }} · @{{ row.advertiser_handle }}</p></div>
    <p class="tools"><span class="tag" :class="tone(row.review_status)">심사 {{ CAMPAIGN[row.review_status] }}</span><span class="tag" :class="tone(row.delivery_status)">{{ CAMPAIGN[row.delivery_status] }}</span></p>
    <dl>
      <div><dt>기간</dt><dd>{{ when(row.starts_at) }} ~ {{ when(row.ends_at) }}</dd></div>
      <div><dt>예산</dt><dd>하루 {{ won(row.daily_budget) }}, 전체 {{ won(row.total_budget) }}</dd></div>
      <div><dt>단가</dt><dd>{{ row.bid_type === 'cpc' ? '클릭 1회' : '1,000회 노출' }} {{ won(row.bid_amount) }}</dd></div>
      <div><dt>성과</dt><dd>{{ row.served.toLocaleString('ko-KR') }}회 내보냄, 클릭 {{ (row.clicks ?? 0).toLocaleString('ko-KR') }}회, {{ won(row.spend) }} 사용</dd></div>
      <div v-if="row.submitted_at"><dt>심사 요청</dt><dd>{{ when(row.submitted_at) }}</dd></div>
      <div v-if="row.review_note"><dt>심사 의견</dt><dd>{{ row.review_note }}</dd></div>
      <div v-if="row.suspend_reason"><dt>중단 사유</dt><dd>{{ row.suspend_reason }}</dd></div>
    </dl>
    <div v-for="[label, spent, limit] in budgets" :key="label" class="stack">
      <label>{{ label }} 예산 사용률 {{ (spent * 100 / limit).toFixed(1) }}% · 남은 금액 {{ won(Math.max(0, limit - spent)) }}
        <progress :value="spent" :max="limit" />
      </label>
    </div>
    <p v-if="row.delivery_reasons?.length" class="warn">송출 제한 · {{ row.delivery_reasons.join(' · ') }}</p>
    <p v-else-if="row.low_balance && row.delivery_status === 'ACTIVE'" class="warn">잔액이 클릭 두 번의 비용보다 적습니다.</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="row.review_status === 'PENDING' && row.delivery_status !== 'ENDED'">
      <h3>캠페인 심사</h3>
      <p v-if="!ready" class="muted">승인하려면 아래 소재를 먼저 승인해 주세요.</p>
      <ReviewForm :steps="ready ? [['approved', '승인'], ['rejected', '반려']] : [['rejected', '반려']]" :run="review" @done="name => emit('done', `'${row.name}' 캠페인을 ${name}했습니다.`)" />
    </template>
    <template v-for="group in row.groups" :key="group.id">
      <p class="group"><b>{{ group.name || '그룹 #' + group.id }}</b> {{ targetText(group.targets) }}<template v-if="group.status !== 'active'">, 꺼짐</template></p>
      <template v-for="creative in group.creatives" :key="creative.id + '-' + creative.version + creative.review_status">
        <AdReview :item="creative" @done="refresh" />
      </template>
    </template>
    <p v-if="!row.groups.length" class="muted">아직 대상과 소재가 없습니다.</p>
    <template v-if="steps.length">
      <h3>조치</h3>
      <p class="muted">강제 중단은 광고주가 풀 수 없고, 사유가 광고주에게 보입니다.</p>
      <ReasonForm :key="steps.join()" :steps="steps" :danger="['suspend', 'end']" :run="change" @done="message => emit('done', message)" />
    </template>
  </div>
</template>
<style scoped>
dl { margin: 0; display: grid; gap: 8px; }
dl div { display: grid; grid-template-columns: 72px minmax(0, 1fr); }
dt { color: var(--muted); }
dd { margin: 0; }
.group { padding-top: 12px; border-top: 1px solid var(--line); }
</style>

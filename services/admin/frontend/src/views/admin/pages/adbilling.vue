<script setup>
import ConsoleIcon from '../../../components/admin/ConsoleIcon.vue'
import { computed, inject, nextTick, ref } from 'vue'
import { useResource } from '../../../api/admin/resource'
import { api } from '../../../api/admin/session'
import MetricCards from '../../../components/admin/MetricCards.vue'
import ReasonForm from '../../../components/admin/ReasonForm.vue'
import ListPager from '../../../components/admin/ListPager.vue'
import RequestStatus from '../../../components/admin/RequestStatus.vue'
import { MONEY, won } from '../ads'
import { when } from '../format'
defineOptions({ name: 'ConsoleAdBilling' })
const SIZE = 20
const type = ref('')
const page = ref(1)
const total = useResource(() => 'admin/ads/billing/summary')
const filters = computed(() => type.value ? { type: type.value } : {})
const transactions = 'admin/ads/billing/transactions'
const list = useResource(() => transactions + '?' + new URLSearchParams({ page: page.value, size: SIZE, ...filters.value }))
const download = computed(() => '/api/' + transactions + '/export?' + new URLSearchParams(filters.value))
const picked = ref(null)
const panel = ref(null)
const notify = inject('notify', () => {})
let key = ''
const cards = computed(() => {
  const data = total.data.value
  return [
    { name: '남은 잔액', value: data.balance, unit: '원', hint: '모든 광고주 합계' },
    { name: '지급한 크레딧', value: data.credited, unit: '원', hint: '지금까지 지급한 합계' },
    { name: '클릭 과금', value: data.charged, unit: '원', hint: '클릭으로 빠진 합계' },
    { name: '과금 취소', value: data.reversed, unit: '원', hint: '광고주에게 돌려준 합계' },
  ]
})
async function pick(row) {
  picked.value = row
  // 다시 눌러도 한 번만 취소되도록 거래를 고를 때 키를 정한다.
  key = crypto.randomUUID()
  await nextTick()
  panel.value?.scrollIntoView({ block: 'nearest' })
  panel.value?.focus()
}
const reverse = (_, reason) => api('admin/ads/billing/adjustments', {
  method: 'POST', key, body: { type: 'CLICK_REVERSAL', advertiser_id: picked.value.advertiser_id, original_transaction_id: picked.value.transaction_id, reason },
})
function done(message) {
  picked.value = null
  notify(message)
  total.reload()
  list.reload()
}
</script>
<template>
  <section class="stack">
    <p class="muted">실제 결제가 아닌 시험용 가상 금액입니다. 크레딧은 <a href="#advertisers">광고주</a>에서 지급합니다.</p>
    <RequestStatus :busy="total.busy.value" :error="total.error.value" @retry="total.reload" />
    <template v-if="total.data.value">
      <MetricCards :items="cards" />
      <article v-if="total.data.value.mismatches != null" class="panel stack">
        <h2>가상 광고비 원장 대조</h2>
        <p>과금 {{ total.data.value.charge_count }}건 · 취소 {{ total.data.value.reversal_count }}건 · 순과금 {{ total.data.value.charge_count - total.data.value.reversal_count }}건 ({{ won(total.data.value.net_spend) }})</p>
        <p v-if="total.data.value.mismatches" class="warn" role="alert">잔액 불일치 {{ total.data.value.mismatches }}곳 · 차액 절댓값 합계 {{ won(total.data.value.absolute_gap) }}</p>
        <p v-else>광고주별 거래 합계와 현재 잔액이 일치합니다.</p>
        <small>전체 기간 · {{ when(total.data.value.as_of) }} 기준</small>
      </article>
    </template>
    <div class="tools">
      <select v-model="type" aria-label="거래 종류" @change="page = 1"><option value="">모든 거래</option><option v-for="(name, id) in MONEY" :key="id" :value="id">{{ name }}</option></select>
      <button class="with-icon" @click="total.reload(); list.reload()"><ConsoleIcon name="refresh" />새로고침</button>
      <a v-if="list.data.value?.total" download class="with-icon" :href="download"><ConsoleIcon name="download" />조회 결과 {{ list.data.value.total.toLocaleString('ko-KR') }}건 CSV 다운로드</a>
    </div>
    <article v-if="picked" ref="panel" class="panel stack" tabindex="-1" aria-label="과금 취소">
      <div class="line"><h2>과금 취소</h2><button @click="picked = null">닫기</button></div>
      <p>{{ picked.advertiser_name }}, {{ when(picked.created_at) }}에 과금한 {{ won(-picked.amount) }}을 잔액과 캠페인 예산에 돌려줍니다.</p>
      <ReasonForm :key="picked.transaction_id" :steps="[['reverse', '과금 취소']]" :danger="['reverse']" :run="reverse" @done="done" />
    </article>
    <RequestStatus :busy="list.busy.value" :error="list.error.value" @retry="list.reload" />
    <article v-if="list.data.value" class="panel stack">
      <p v-if="!list.data.value.items.length" class="muted">거래가 없습니다.</p>
      <div v-else class="scroll" tabindex="0" role="region" aria-label="거래 내역 표"><table>
        <thead><tr><th class="when">시각</th><th class="who">광고주</th><th class="kind">종류</th><th class="why">사유</th><th class="number">금액</th><th class="number">잔액</th><th class="act">처리</th></tr></thead>
        <tbody><tr v-for="row in list.data.value.items" :key="row.transaction_id">
          <td class="when">{{ when(row.created_at) }}</td><td class="who">{{ row.advertiser_name }}</td><td class="kind">{{ MONEY[row.type] }}</td>
          <td class="why">{{ row.reason ?? (row.campaign_id ? '캠페인 #' + row.campaign_id : '—') }}</td>
          <td class="number amount" :class="{ plus: row.amount > 0 }">{{ row.amount > 0 ? '+' : '' }}{{ won(row.amount) }}</td><td class="number left">{{ won(row.balance_after) }}</td>
          <td class="act"><small v-if="row.is_reversed">취소됨</small><button v-else-if="row.type === 'CLICK_CHARGE'" :aria-label="`거래 ${row.transaction_id} 취소`" @click="pick(row)">취소</button></td>
        </tr></tbody>
      </table></div>
      <ListPager v-if="list.data.value.total" v-model="page" :total="list.data.value.total" :size="SIZE" />
    </article>
  </section>
</template>
<style scoped>
.when { width: 15%; }
.who { width: 18%; }
.kind { width: 14%; }
.why { width: 24%; min-width: 160px; white-space: normal; overflow-wrap: anywhere; }
.amount { font-weight: 700; }
.plus { color: #13745c; }
@media (max-width: 660px) {
  thead { position: absolute; clip-path: inset(50%); width: 1px; height: 1px; overflow: hidden; }
  table, tbody { display: block; }
  tr { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 2px 12px; padding: 14px 0; border-bottom: 1px solid var(--line); }
  tr:last-child { border-bottom: 0; }
  .ops td { display: block; width: auto; height: auto; min-width: 0; padding: 0; border: 0; }
  .kind { order: 1; font-weight: 700; }
  .amount { order: 2; }
  .who { order: 3; }
  .left { order: 4; color: var(--muted); font-size: 13px; }
  .left::before { content: '잔액 '; }
  .why { order: 5; }
  .act { order: 6; }
  .when { order: 7; color: var(--muted); font-size: 13px; }
}
</style>

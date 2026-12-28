<script setup>
import { computed, nextTick, ref } from 'vue'
import { useResource } from '../../../api/admin/resource'
import { api } from '../../../api/admin/session'
import MetricCards from '../../../components/admin/MetricCards.vue'
import ReasonForm from '../../../components/admin/ReasonForm.vue'
import RequestStatus from '../../../components/admin/RequestStatus.vue'
import { MONEY, won } from '../ads'
import { when } from '../format'
defineOptions({ name: 'ConsoleAdBilling' })
const SIZE = 20
const type = ref('')
const page = ref(1)
const total = useResource(() => 'admin/ads/billing/summary')
const list = useResource(() => 'admin/ads/billing/transactions?' + new URLSearchParams({ page: page.value, size: SIZE, ...(type.value && { type: type.value }) }))
const picked = ref(null)
const panel = ref(null)
const notice = ref('')
let key = ''
const cards = computed(() => {
  const data = total.data.value
  return [
    { name: '남은 잔액', value: data.balance, unit: '원', hint: '모든 광고주 합계' },
    { name: '지급한 크레딧', value: data.credited, unit: '원' },
    { name: '클릭 과금', value: data.charged, unit: '원' },
    { name: '과금 취소', value: data.reversed, unit: '원' },
  ]
})
async function pick(row) {
  picked.value = row
  notice.value = ''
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
  notice.value = message
  total.reload()
  list.reload()
}
</script>
<template>
  <section class="stack">
    <p class="muted">실제 결제가 아닌 시험용 가상 금액입니다. 크레딧은 광고주 화면에서 지급합니다.</p>
    <RequestStatus :busy="total.busy.value" :error="total.error.value" @retry="total.reload" />
    <MetricCards v-if="total.data.value" :items="cards" />
    <div class="tools">
      <select v-model="type" aria-label="거래 종류" @change="page = 1"><option value="">모든 거래</option><option v-for="(name, id) in MONEY" :key="id" :value="id">{{ name }}</option></select>
      <button @click="total.reload(); list.reload()">새로고침</button>
    </div>
    <p v-if="notice" class="panel" role="status">{{ notice }}</p>
    <article v-if="picked" ref="panel" class="panel stack" tabindex="-1" aria-label="과금 취소">
      <div class="line"><h2>과금 취소</h2><button @click="picked = null">닫기</button></div>
      <p>{{ picked.advertiser_name }}, {{ when(picked.created_at) }}에 과금한 {{ won(-picked.amount) }}을 잔액과 캠페인 예산에 돌려줍니다.</p>
      <ReasonForm :key="picked.transaction_id" :steps="[['reverse', '과금 취소']]" :danger="['reverse']" :run="reverse" @done="done" />
    </article>
    <RequestStatus :busy="list.busy.value" :error="list.error.value" @retry="list.reload" />
    <article v-if="list.data.value" class="panel stack">
      <p v-if="!list.data.value.items.length" class="muted">거래가 없습니다.</p>
      <div v-else class="scroll" tabindex="0" role="region" aria-label="거래 내역 표"><table>
        <thead><tr><th>시각</th><th>광고주</th><th>종류</th><th class="number">금액</th><th class="number">잔액</th><th>사유</th><th></th></tr></thead>
        <tbody><tr v-for="row in list.data.value.items" :key="row.transaction_id">
          <td>{{ when(row.created_at) }}</td><td>{{ row.advertiser_name }}</td><td>{{ MONEY[row.type] }}</td>
          <td class="number">{{ won(row.amount) }}</td><td class="number">{{ won(row.balance_after) }}</td>
          <td>{{ row.reason ?? (row.campaign_id ? '캠페인 #' + row.campaign_id : '—') }}</td>
          <td><small v-if="row.is_reversed">취소됨</small><button v-else-if="row.type === 'CLICK_CHARGE'" :aria-label="`거래 ${row.transaction_id} 취소`" @click="pick(row)">취소</button></td>
        </tr></tbody>
      </table></div>
      <div v-if="list.data.value.total > SIZE" class="line"><small>{{ page }} 페이지, 전체 {{ list.data.value.total }}건</small><div class="tools">
        <button :disabled="page === 1" @click="page--">이전</button><button :disabled="page * SIZE >= list.data.value.total" @click="page++">다음</button>
      </div></div>
    </article>
  </section>
</template>
<style scoped>
.ops .number { text-align: right; white-space: nowrap; }
</style>

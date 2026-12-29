<script setup>
import { computed, ref, watch } from 'vue'
import { billing, transactions } from '../api'
import { lastDays, nextDay, wonText } from '../campaign'

const emit = defineEmits(['expired'])
const TYPES = { VIRTUAL_CREDIT: '크레딧 받음', CLICK_CHARGE: '클릭 비용', CLICK_REVERSAL: '클릭 비용 취소' }
const SIZE = 20
const today = lastDays(1).until
const money = ref(null)
const list = ref(null)
const type = ref('')
const from = ref(lastDays(30).from)
const until = ref(today)
const page = ref(1)
const loading = ref(false)
const error = ref('')
let latest = 0

async function load() {
  const request = ++latest
  error.value = ''
  if (!from.value || !until.value || from.value > until.value) {
    error.value = '시작일은 종료일보다 늦을 수 없어요.'
    return
  }
  loading.value = true
  try {
    const params = { from: from.value, to: nextDay(until.value), type: type.value, page: page.value, size: SIZE }
    const result = await Promise.all([billing(), transactions(params)])
    if (request === latest) [money.value, list.value] = result
  } catch (err) {
    if (err.status === 401) emit('expired')
    else if (request === latest) error.value = err.message
  } finally {
    if (request === latest) loading.value = false
  }
}
watch([type, from, until], () => {
  if (page.value === 1) load()
  else page.value = 1
})
watch(page, load, { immediate: true })
const pages = computed(() => Math.max(1, Math.ceil(list.value.total / SIZE)))
const when = value => new Date(value).toLocaleString('ko-KR', { timeZone: 'Asia/Seoul', month: 'long', day: 'numeric', hour: 'numeric', minute: '2-digit' })
</script>
<template>
  <section>
    <h1>광고비</h1>
    <p class="sub">실제 돈이 아닌 시험용 가상 금액이에요. 잔액은 운영팀이 넣어 줘요.</p>
    <dl v-if="money" class="money num">
      <div><dt>남은 잔액</dt><dd>{{ wonText(money.balance) }}</dd></div>
      <div><dt>지금까지 쓴 광고비</dt><dd>{{ wonText(money.total_spend) }}</dd></div>
      <div><dt>진행할 광고의 총예산</dt><dd>{{ wonText(money.campaign_budget) }}</dd></div>
    </dl>
    <h2>내역</h2>
    <div class="filters form">
      <select v-model="type" class="pick" aria-label="내역 종류"><option value="">모든 내역</option><option v-for="(label, key) in TYPES" :key="key" :value="key">{{ label }}</option></select>
      <input v-model="from" type="date" :max="until" aria-label="시작일"><span>~</span><input v-model="until" type="date" :min="from" :max="today" aria-label="종료일">
    </div>
    <div v-if="error" class="alert" role="alert">{{ error }} <button class="btn line" @click="load">다시 시도</button></div>
    <div v-else-if="!list" class="skeleton" role="status" aria-label="내역을 불러오는 중"></div>
    <div v-else-if="!list.items.length" class="empty"><h2>이 기간에는 내역이 없어요</h2><p class="sub">광고를 누른 사람이 생기면 비용이 여기에 쌓여요.</p></div>
    <template v-else>
      <ul :class="{ stale: loading }">
        <li v-for="row in list.items" :key="row.transaction_id">
          <div><strong>{{ TYPES[row.type] }}</strong><p class="sub">{{ when(row.created_at) }}<template v-if="row.campaign_id">, <a :href="'#/ads/' + row.campaign_id">{{ row.campaign_name }}</a></template></p></div>
          <p class="num amount"><strong :class="{ plus: row.amount > 0 }">{{ row.amount > 0 ? '+' : '' }}{{ wonText(row.amount) }}</strong><span class="sub">잔액 {{ wonText(row.balance_after) }}</span></p>
        </li>
      </ul>
      <nav v-if="pages > 1" class="pages" aria-label="내역 쪽">
        <button class="btn" :disabled="page === 1 || loading" @click="page--">이전</button><span class="num">{{ page }} / {{ pages }}</span><button class="btn" :disabled="page >= pages || loading" @click="page++">다음</button>
      </nav>
    </template>
  </section>
</template>
<style scoped>
.money { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 24px; margin: 28px 0 40px; }
dt { color: var(--muted); }
dd { font-size: 24px; font-weight: 700; letter-spacing: -.5px; }
.money div:first-child dd { font-size: 36px; line-height: 1.2; letter-spacing: -1px; }
.money div { display: flex; flex-direction: column; justify-content: flex-end; }
h2 { font-size: 18px; }
.filters { display: flex; align-items: center; gap: 8px; margin: 14px 0 12px; max-width: 560px; }
.skeleton { height: 260px; }
li { display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 14px 0; border-bottom: 1px solid var(--soft); }
li a:hover { text-decoration: underline; }
.amount { text-align: right; flex: none; }
.amount strong { display: block; font-size: 16px; }
.amount span { font-size: 13px; }
.plus { color: var(--on); }
.stale { opacity: .5; }
.pages { display: flex; justify-content: center; align-items: center; gap: 16px; margin-top: 20px; }
@media (max-width: 640px) {
  .money { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .money div:first-child { grid-column: 1 / -1; }
  dd { font-size: 20px; }
  .filters { flex-wrap: wrap; }
  .filters input { flex: 1; }
}
</style>

<script setup>
import { computed, inject, nextTick, ref } from 'vue'
import { useResource } from '../../../api/admin/resource'
import { api } from '../../../api/admin/session'
import AdReview from '../../../components/admin/AdReview.vue'
import CampaignPanel from '../../../components/admin/CampaignPanel.vue'
import MetricCards from '../../../components/admin/MetricCards.vue'
import RequestStatus from '../../../components/admin/RequestStatus.vue'
import { CAMPAIGN } from '../ads'
import { when } from '../format'
defineOptions({ name: 'ConsoleAdOverview' })
const SIZE = 20
const TYPES = { CAMPAIGN: '캠페인', CREATIVE: '소재' }
const days = ref(7)
const type = ref('')
const page = ref(1)
const now = useResource(() => 'admin/ads/dashboard?days=' + days.value)
const queue = useResource(() => 'admin/ads/review-queue?' + new URLSearchParams({ page: page.value, size: SIZE, ...(type.value && { type: type.value }) }))
const selected = ref(null)
const detail = ref(null)
const failure = ref('')
const notify = inject('notify', () => {})
let revision = 0
const cards = computed(() => {
  const data = now.data.value
  return [
    { name: '진행 중인 캠페인', value: data.campaigns.ACTIVE ?? 0, unit: '개', hint: '지금 나가고 있는 광고' },
    { name: '심사 대기', value: data.waiting.campaigns + data.waiting.creatives, unit: '건', hint: `캠페인 ${data.waiting.campaigns}, 소재 ${data.waiting.creatives}` },
    { name: '내보낸 횟수', value: data.served, unit: '회', hint: `최근 ${data.days}일` },
    { name: '사용한 광고비', value: data.spend, unit: '원', hint: `가상 금액, 남은 잔액 ${data.balance.toLocaleString('ko-KR')}원` },
  ]
})
const max = computed(() => Math.max(1, ...now.data.value.daily.map(day => day.served)))
function waitingSince(value) {
  if (!value) return ''
  const minutes = Math.max(0, Math.floor((Date.now() - Date.parse(value)) / 60000))
  return minutes < 60 ? minutes + '분 대기' : Math.floor(minutes / 60) + '시간 대기'
}
const others = computed(() => Object.entries(now.data.value.campaigns).filter(([key]) => key !== 'ACTIVE'))

async function open(row) {
  const current = ++revision
  selected.value = null
  failure.value = ''
  detail.value?.focus()
  if (window.innerWidth <= 1050) detail.value?.scrollIntoView({ block: 'start' })
  try {
    const item = await api(`admin/${row.type === 'CAMPAIGN' ? 'ad-campaigns' : 'ad-creatives'}/${row.id}`)
    if (current === revision) selected.value = { type: row.type, item }
  } catch (err) {
    if (current === revision) failure.value = err.message
  }
}
async function done(message) {
  revision++
  selected.value = null
  await nextTick()
  if (page.value > 1 && queue.data.value?.items.length === 1) page.value--
  else queue.reload()
  now.reload()
  notify(message)
}
</script>
<template>
  <section class="stack">
    <div class="tools">
      <button v-for="n in [7, 30]" :key="n" :class="{ primary: days === n }" :aria-pressed="days === n" @click="days = n">최근 {{ n }}일</button>
      <button @click="now.reload(); queue.reload()">새로고침</button>
    </div>
    <RequestStatus :busy="now.busy.value" :error="now.error.value" @retry="now.reload" />
    <template v-if="now.data.value">
      <MetricCards :items="cards" />
      <article class="panel stack">
        <div class="line"><h2>날짜별 내보낸 횟수</h2><small>오늘 포함, 한국 시간</small></div>
        <div class="plot" role="group" aria-label="날짜별 내보낸 횟수">
          <div v-for="(day, i) in now.data.value.daily" :key="day.date" tabindex="0" :aria-label="`${day.date} ${day.served}회`" :title="`${day.date} ${day.served.toLocaleString('ko-KR')}회`">
            <i :style="{ height: 100 * day.served / max + '%' }"></i><span v-if="i % Math.ceil(days / 7) === 0">{{ day.date.slice(5).replace('-', '/') }}</span>
          </div>
        </div>
        <p v-if="others.length" class="tools"><small v-for="[key, n] in others" :key="key">{{ CAMPAIGN[key] }} {{ n }}개</small></p>
      </article>
    </template>
    <div class="line"><h2>심사 대기</h2>
      <select v-model="type" aria-label="심사 대상" @change="page = 1"><option value="">전체</option><option v-for="(name, key) in TYPES" :key="key" :value="key">{{ name }}</option></select>
    </div>
    <RequestStatus :busy="queue.busy.value" :error="queue.error.value" @retry="queue.reload" />
    <div class="split">
      <div v-if="queue.data.value" class="panel stack">
        <p v-if="!queue.data.value.items.length" class="muted">심사를 기다리는 광고가 없습니다.</p>
        <ul v-else>
          <li v-for="row in queue.data.value.items" :key="row.type + row.id">
            <span class="tag">{{ TYPES[row.type] }}</span>
            <div><b>{{ row.name }}</b><small>{{ row.advertiser_name }}, {{ when(row.submitted_at) }} 요청 · {{ waitingSince(row.submitted_at) }}</small></div>
            <button :aria-label="`${TYPES[row.type]} ${row.name} 심사`" @click="open(row)">심사</button>
          </li>
        </ul>
        <div v-if="queue.data.value.total > SIZE" class="line"><small>{{ page }} 페이지, 전체 {{ queue.data.value.total }}건</small><div class="tools">
          <button :disabled="page === 1" @click="page--">이전</button><button :disabled="page * SIZE >= queue.data.value.total" @click="page++">다음</button>
        </div></div>
      </div>
      <article ref="detail" class="panel stack side" tabindex="-1" aria-label="심사 상세">
        <p v-if="failure" role="alert">{{ failure }}</p>
        <CampaignPanel v-else-if="selected?.type === 'CAMPAIGN'" :key="selected.item.id" :item="selected.item" @done="done" />
        <AdReview v-else-if="selected" :key="'c' + selected.item.id" :item="selected.item" @done="done" />
        <p v-else class="muted">목록에서 심사할 광고를 고르세요. 소재를 먼저 승인해야 캠페인을 승인할 수 있습니다.</p>
      </article>
    </div>
  </section>
</template>
<style scoped>
ul { list-style: none; margin: 0; padding: 0; }
li { display: grid; grid-template-columns: 62px minmax(0, 1fr) auto; align-items: center; gap: 12px; padding: 12px 0; border-bottom: 1px solid var(--line); }
li:last-child { border-bottom: 0; }
li small { display: block; }
.tag { justify-self: start; }
.plot { display: flex; gap: 2%; height: 140px; margin: 8px 8px 20px; border-bottom: 1px solid #d6deef; }
.plot div { position: relative; flex: 1; display: flex; align-items: flex-end; justify-content: center; }
.plot i { width: 85%; max-width: 36px; border-radius: 4px 4px 0 0; background: #5682f4; }
.plot span { position: absolute; top: calc(100% + 4px); color: var(--muted); font-size: 11px; white-space: nowrap; }
@media (min-width: 1051px) { .side { position: sticky; top: 16px; max-height: 94vh; overflow: auto; } }
</style>

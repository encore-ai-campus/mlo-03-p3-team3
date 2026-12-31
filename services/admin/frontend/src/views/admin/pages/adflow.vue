<script setup>
import { computed, inject, nextTick, ref } from 'vue'
import { useResource } from '../../../api/admin/resource'
import { api } from '../../../api/admin/session'
import { useSubmit } from '../../../api/admin/submit'
import AdFlow from '../../../components/admin/AdFlow.vue'
import ConsoleIcon from '../../../components/admin/ConsoleIcon.vue'
import ListPager from '../../../components/admin/ListPager.vue'
import RequestStatus from '../../../components/admin/RequestStatus.vue'
import { approveCampaigns } from '../ads'
import { when } from '../format'
defineOptions({ name: 'ConsoleAdFlow' })
const SIZE = 20
const page = ref(1)
const queue = useResource(() => 'admin/ads/review-queue?' + new URLSearchParams({ type: 'CAMPAIGN', page: page.value, size: SIZE }))
const selected = ref(null)
const detail = ref(null)
const failure = ref('')
const notify = inject('notify', () => {})
let revision = 0

async function open(id) {
  const current = ++revision
  selected.value = null
  failure.value = ''
  detail.value?.focus({ preventScroll: true })
  if (window.innerWidth <= 1050) detail.value?.scrollIntoView({ block: 'start' })
  try {
    const item = await api('admin/ad-campaigns/' + id)
    if (current === revision) selected.value = item
  } catch (err) {
    if (current === revision) failure.value = err.message
  }
}
// 지금 광고를 끝낸 뒤에만 다음 캠페인을 연다.
async function next() {
  const done = selected.value?.id
  await queue.reload()
  const row = queue.data.value?.items.find(item => item.id !== done)
  if (row) return open(row.id)
  revision++
  selected.value = null
  await nextTick()
  notify('심사를 기다리는 광고를 모두 처리했습니다.')
}

// 여러 캠페인을 한 번에 승인한다. 요청과 감사 기록은 한 건씩 남는다.
const marked = ref([])
const failed = ref([])
// 지금 보이는 쪽의 캠페인을 모두 고르거나 푼다.
const ids = computed(() => queue.data.value?.items.map(row => row.id) ?? [])
const all = computed({
  get: () => ids.value.length > 0 && ids.value.every(id => marked.value.includes(id)),
  set: on => { marked.value = on ? [...ids.value] : [] },
})
const { busy, submit } = useSubmit()
const approve = () => submit(async () => {
  const rows = queue.data.value.items.filter(row => marked.value.includes(row.id))
  const result = await approveCampaigns(rows, api)
  failed.value = result.failed
  marked.value = result.failed.map(row => row.id)
  if (result.done.length) notify(`캠페인 ${result.done.length}개를 승인했습니다.`)
  await queue.reload()
  // 열어 둔 캠페인이 함께 승인됐으면 다음 단계가 보이게 다시 읽는다.
  if (result.done.some(row => row.id === selected.value?.id)) open(selected.value.id)
})
</script>
<template>
  <section class="stack">
    <div class="line">
      <p class="muted">소재 심사, 캠페인 승인, 크레딧 지급, 송출 확인을 광고 하나씩 끝까지 처리합니다.</p>
      <button class="with-icon" @click="queue.reload()"><ConsoleIcon name="refresh" />새로고침</button>
    </div>
    <RequestStatus :busy="queue.busy.value" :error="queue.error.value" @retry="queue.reload" />
    <div class="split">
      <div v-if="queue.data.value" class="panel stack">
        <div class="line"><h2>심사 대기 캠페인</h2>
          <button class="primary" :disabled="busy || !marked.length" @click="approve">고른 {{ marked.length }}개 승인</button></div>
        <small>한 번에 승인할 수 있는 것은 소재 심사가 모두 끝난 캠페인입니다. 반려는 캠페인을 열어 이유를 적습니다.</small>
        <div v-if="failed.length" class="warn note" role="alert">
          <p>승인하지 못한 캠페인 {{ failed.length }}개</p>
          <p v-for="row in failed" :key="row.id">'{{ row.name }}' · {{ row.reason }}</p>
        </div>
        <p v-if="!queue.data.value.items.length" class="muted">심사를 기다리는 캠페인이 없습니다.</p>
        <label v-else class="every"><input v-model="all" type="checkbox">이 쪽의 캠페인 {{ ids.length }}개 모두 고르기</label>
        <ul v-if="ids.length">
          <li v-for="row in queue.data.value.items" :key="row.id" :class="{ picked: row.id === selected?.id }">
            <input v-model="marked" type="checkbox" :value="row.id" :aria-label="row.name + ' 고르기'">
            <div><b>{{ row.name }}</b><small>{{ row.advertiser_name }} · {{ when(row.submitted_at) }} 요청</small></div>
            <button :aria-label="`캠페인 ${row.name} 처리`" class="with-icon" @click="open(row.id)">처리<ConsoleIcon name="next" :size="14" /></button>
          </li>
        </ul>
        <ListPager v-if="queue.data.value.total" v-model="page" :total="queue.data.value.total" :size="SIZE" />
      </div>
      <article ref="detail" class="panel stack side" tabindex="-1" aria-label="광고 처리">
        <p v-if="failure" role="alert">{{ failure }}</p>
        <AdFlow v-else-if="selected" :key="selected.id" :item="selected" @changed="queue.reload()" @next="next" />
        <p v-else class="muted">목록에서 처리할 캠페인을 고르세요.</p>
      </article>
    </div>
  </section>
</template>
<style scoped>
.split { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
ul { list-style: none; margin: 0; padding: 0; }
li { display: grid; grid-template-columns: 20px minmax(0, 1fr) auto; align-items: center; gap: 12px; padding: 12px 8px; border-bottom: 1px solid var(--line); }
li:last-child { border-bottom: 0; }
li.picked { background: #f3f7ff; }
li small { display: block; }
input { width: 18px; height: 18px; }
.every { display: flex; align-items: center; gap: 12px; padding: 0 8px; color: var(--muted); font-size: 13px; }
.note { padding: 10px 12px; border-radius: 8px; }
@media (max-width: 1050px) { .split { grid-template-columns: minmax(0, 1fr); } }
@media (min-width: 1051px) { .side { position: sticky; top: 85px; max-height: calc(100dvh - 101px); overflow: auto; } }
</style>

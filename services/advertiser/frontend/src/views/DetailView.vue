<script setup>
import { computed, nextTick, ref } from 'vue'
import { campaign, changeState, editCampaign, groupsWithCreatives, targetingOptions } from '../api'
import { canEdit, changed as changes, clickRate, countText, dateText, dayEnd, dayStart, kstDay, lockedText, needsSubmit, periodText, STATES, wonText } from '../campaign'
import AdActions from '../components/AdActions.vue'
import AdGroups from '../components/AdGroups.vue'
import CampaignForm from '../components/CampaignForm.vue'
import EditDialog from '../components/EditDialog.vue'
import ServedChart from '../components/ServedChart.vue'
import { useTask } from '../task'

const props = defineProps({ id: { type: String, required: true }, wish: { type: Array, default: () => [] } })
const emit = defineEmits(['changed', 'expired', 'notify'])
const data = ref(null)
const groups = ref([])
const options = ref({ interests: [], cpc_amount: 0 })
const failure = ref('')
const { error, run } = useTask(emit, err => err.status === 404 ? '광고를 찾을 수 없어요.' : err.message)
const { busy, run: send } = useTask(emit, err => { failure.value = err.message })
const form = ref(null)
const groupList = ref(null)
let before = null

const load = () => run(async () => {
  [data.value, groups.value, options.value] = await Promise.all([campaign(props.id), groupsWithCreatives(props.id), targetingOptions()])
})
load().then(openWish)
// 성과에서 '예산 고치기'나 '소재 고치기'로 왔으면 그 창을 연다. 새로고침하면 다시 열지 않도록 주소는 되돌린다.
async function openWish() {
  const [kind, id] = props.wish
  if (!data.value || !['budget', 'creative'].includes(kind)) return
  history.replaceState(history.state, '', '#/ads/' + props.id)
  failure.value = lockedText(data.value)
  if (failure.value) return
  if (kind === 'budget') return open()
  await nextTick()
  if (!groupList.value.openById(Number(id))) failure.value = '고칠 소재를 찾을 수 없어요.'
}
// 바꾼 뒤에는 심사 상태까지 달라질 수 있어 모두 다시 읽는다.
async function refresh(title, text) {
  failure.value = ''
  emit('notify', title, text)
  await load()
  if (data.value) emit('changed', data.value)
}
function failed(message) {
  failure.value = message
}
const promoted = computed(() => groups.value.some(group => group.creatives.some(row => row.landing_type === 'post')))
const editable = computed(() => canEdit(data.value))
function open() {
  const { name, starts_at, ends_at, daily_budget, total_budget } = data.value
  before = { name, start: kstDay(starts_at), end: kstDay(ends_at), daily_budget, total_budget }
  form.value = { ...before }
}
async function save() {
  const { start, end, ...body } = changes(form.value, before)
  if (start) body.starts_at = dayStart(start)
  if (end) body.ends_at = dayEnd(end)
  if (!Object.keys(body).length) return
  await editCampaign(props.id, body)
  await refresh('저장했어요')
}
const submit = () => send(async () => {
  await changeState(props.id, 'submit')
  await refresh('심사를 요청했어요', '심사하는 동안에는 고칠 수 없어요.')
})
const numbers = computed(() => [
  ['화면에서 본 횟수', countText(data.value.results?.viewable)],
  ['본 사람', countText(data.value.results?.reach)],
  ['클릭', countText(data.value.results?.clicks)],
  ['클릭률', clickRate(data.value.results)],
])
const recent = computed(() => data.value.daily.reduce((sum, day) => sum + day.served, 0))
</script>
<template>
  <section>
    <a class="back" href="#/ads">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 5l-7 7 7 7" /></svg>광고 목록
    </a>
    <div v-if="error" class="alert" role="alert">{{ error }} <button class="btn line" @click="load">다시 시도</button></div>
    <div v-else-if="!data" class="skeleton loading" role="status" aria-label="광고를 불러오는 중"></div>
    <template v-else>
      <header>
        <div>
          <h1>{{ data.name }}</h1>
          <p class="meta"><span class="st" :class="STATES[data.state].tone">{{ STATES[data.state].label }}</span><span class="sub num">{{ periodText(data) }}</span></p>
        </div>
        <AdActions :item="data" @changed="(item, title, text) => refresh(title, text)" @failed="failed" @expired="emit('expired')" />
      </header>
      <p v-if="failure" class="alert" role="alert">{{ failure }}</p>
      <p v-if="data.review_note" class="why"><strong>{{ data.state === 'suspended' ? '중단된 이유' : '승인되지 않은 이유' }}</strong> {{ data.review_note }}</p>
      <div v-if="needsSubmit(data, groups)" class="ask">
        <p>{{ data.state === 'rejected' ? '내용을 고친 뒤 심사를 다시 요청하세요.' : '심사를 받아야 광고가 나가요.' }}</p>
        <button class="btn pri" :disabled="busy" @click="submit">심사 요청</button>
      </div>
      <p v-if="data.state === 'exhausted'" class="why">예산이나 잔액이 클릭 한 번 값보다 적어 멈췄어요. 예산을 늘리거나 <a href="#/billing">남은 잔액</a>을 확인하세요.</p>
      <div class="columns">
        <div>
          <h2>최근 30일</h2>
          <p class="total"><strong class="num">{{ countText(recent) }}</strong> 번 내보냈어요</p>
          <ServedChart v-if="recent" :daily="data.daily" />
          <p v-else class="sub">{{ data.served ? '최근 30일에는 내보낸 기록이 없어요.' : '아직 내보낸 기록이 없어요.' }}</p>
          <dl class="numbers"><div v-for="[label, value] in numbers" :key="label"><dt>{{ label }}</dt><dd class="num">{{ value }}</dd></div></dl>
          <p v-if="data.aggregation === 'unavailable'" class="alert">노출과 클릭을 조회하지 못했어요.</p>
          <p v-else-if="!data.results" class="sub">본 횟수와 클릭은 집계가 끝나면 채워져요.</p>
          <p v-else class="sub">본 횟수와 클릭은 시뮬레이션을 뺀 회원만 세요. 내보낸 횟수와 광고비는 모든 회원이에요.</p>
        </div>
        <div>
          <h2>기간과 예산</h2>
          <dl class="facts num">
            <div><dt>기간</dt><dd>{{ promoted && !data.reviewed_at ? '승인된 때부터 ' + periodText(data).replace('기간 ', '') : dateText(data.starts_at) + '부터 ' + dateText(data.ends_at) + '까지' }}</dd></div>
            <div><dt>하루 예산</dt><dd>{{ wonText(data.daily_budget) }}</dd></div>
            <div><dt>총예산</dt><dd>{{ wonText(data.total_budget) }}</dd></div>
            <div><dt>쓴 광고비</dt><dd>{{ wonText(data.spend) }}</dd></div>
            <div v-if="data.submitted_at"><dt>심사 요청</dt><dd>{{ dateText(data.submitted_at) }}</dd></div>
            <div v-if="data.reviewed_at"><dt>심사한 날</dt><dd>{{ dateText(data.reviewed_at) }}</dd></div>
          </dl>
          <button v-if="editable" class="btn" @click="open">기간과 예산 고치기</button>
        </div>
      </div>
      <AdGroups ref="groupList" :campaign-id="data.id" :groups="groups" :interests="options.interests" :editable="editable" @changed="refresh" @failed="failed" @expired="emit('expired')" />
      <EditDialog v-if="form" title="기간과 예산 고치기" note="저장하면 심사를 다시 받아야 나가요." :save="save" @close="form = null" @expired="emit('expired')">
        <CampaignForm v-model="form" :dates="!promoted" :price="options.cpc_amount" />
      </EditDialog>
    </template>
  </section>
</template>
<style scoped>
.back { display: inline-flex; align-items: center; gap: 4px; min-height: 36px; margin: -8px 0 12px -4px; color: var(--muted); }
.back:hover { color: black; }
.loading { height: 420px; }
header { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }
.meta { display: flex; flex-wrap: wrap; gap: 4px 14px; margin-top: 6px; }
.alert { margin-top: 16px; }
.why, .ask { margin-top: 16px; }
.ask { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; padding: 12px 14px; border-radius: 8px; background: #eaf1ff; }
.columns { display: grid; margin-bottom: 48px; grid-template-columns: minmax(0, 1fr) 320px; gap: 56px; margin-top: 36px; }
.total { margin-top: 12px; font-weight: 700; }
.total strong { font-size: 40px; line-height: 1.1; letter-spacing: -1.5px; }
.numbers { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; margin: 28px 0 10px; padding-top: 20px; border-top: 1px solid var(--soft); }
.numbers dt { color: var(--muted); font-size: 13px; }
.numbers dd { font-size: 22px; font-weight: 700; }
.facts { display: grid; gap: 10px; margin: 14px 0 20px; }
.facts div { display: grid; grid-template-columns: 92px minmax(0, 1fr); }
.facts dt { color: var(--muted); }
@media (max-width: 960px) { .columns { grid-template-columns: minmax(0, 1fr); gap: 36px; } }
@media (max-width: 480px) { .numbers { grid-template-columns: repeat(2, 1fr); } }
</style>

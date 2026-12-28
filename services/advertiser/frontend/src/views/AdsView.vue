<script setup>
import { computed, ref } from 'vue'
import { changeState } from '../api'
import { actionsFor, dateText, daysLeft, snsUrl, STATES } from '../campaign'
import AdThumb from '../components/AdThumb.vue'

const props = defineProps({ items: { type: Array, required: true }, state: { type: String, default: '' } })
const emit = defineEmits(['changed', 'expired'])
const GROUPS = {
  '': { label: '전체', has: () => true },
  active: { label: '진행 중', has: state => ['active', 'paused'].includes(state) },
  review: { label: '검토', has: state => ['preparing', 'in_review', 'rejected', 'ready'].includes(state) },
  ended: { label: '끝남', has: state => state === 'ended' },
}
// 대시보드의 '확인할 일'은 상태 이름으로 들어온다(#/ads/rejected).
const tab = computed(() => GROUPS[props.state] ? props.state
  : Object.keys(GROUPS).find(key => key && GROUPS[key].has(props.state)) ?? '')
const shown = computed(() => props.items.filter(item => GROUPS[tab.value].has(item.state)))
const count = key => props.items.filter(item => GROUPS[key].has(item.state)).length
const busy = ref(0)
const error = ref('')
const notice = ref('')
const ending = ref(null)
const dialog = ref(null)
const DONE = { start: '광고를 시작했어요.', pause: '광고를 멈췄어요. 끝나는 날은 그대로예요.', resume: '광고를 다시 시작했어요.', end: '광고를 끝냈어요.' }

function period(item) {
  if (item.state === 'active' || item.state === 'paused') return `${dateText(item.starts_at)}부터 ${dateText(item.ends_at)}까지, ${daysLeft(item.ends_at)}일 남음`
  if (item.state === 'ended') return `${dateText(item.starts_at)}부터 ${dateText(item.ends_at)}까지`
  return `시작하면 ${Math.max(1, Math.round((new Date(item.ends_at) - new Date(item.starts_at)) / 86400000))}일 동안`
}
function ask(item, step) {
  if (step !== 'end') return run(item, step)
  ending.value = item
  dialog.value.showModal()
}
async function run(item, step) {
  busy.value = item.id
  error.value = notice.value = ''
  try {
    const changed = await changeState(item.id, step)
    notice.value = `${item.name}: ${DONE[step]}`
    emit('changed', changed)
  } catch (err) {
    if (err.status === 401) emit('expired')
    else error.value = err.message
  } finally {
    busy.value = 0
  }
}
function confirmEnd() {
  dialog.value.close()
  run(ending.value, 'end')
}
</script>
<template>
  <section>
    <h1>광고</h1>
    <nav class="tabs" aria-label="광고 상태">
      <a v-for="(group, key) in GROUPS" :key="key" :href="'#/ads' + (key && '/' + key)" :aria-current="tab === key ? 'page' : null">{{ group.label }} <span class="num">{{ count(key) }}</span></a>
    </nav>
    <p v-if="error" class="alert" role="alert">{{ error }}</p>
    <p class="notice" role="status">{{ notice }}</p>
    <ul v-if="shown.length">
      <li v-for="item in shown" :key="item.id">
        <AdThumb :src="item.image_url || ''" :name="item.name" />
        <div class="name"><strong>{{ item.name }}</strong><p class="sub num">{{ period(item) }}</p></div>
        <span class="st" :class="STATES[item.state].tone">{{ STATES[item.state].label }}</span>
        <p class="served num"><strong>{{ item.served.toLocaleString('ko-KR') }}</strong><span class="sub">번 내보냄</span></p>
        <div class="actions">
          <button v-for="[step, label] in actionsFor(item.state)" :key="step" class="btn" :class="{ pri: step === 'start', bad: step === 'end' }" :disabled="busy === item.id" @click="ask(item, step)">{{ label }}</button>
        </div>
        <p v-if="item.state === 'rejected'" class="why"><strong>승인되지 않은 이유</strong> {{ item.review_note }} <a :href="snsUrl() + '/#/ads'">고쳐서 다시 내기</a></p>
      </li>
    </ul>
    <div v-else class="empty">
      <h2>{{ items.length ? '여기에 해당하는 광고가 없어요' : '아직 낸 광고가 없어요' }}</h2>
      <p class="sub">tmi에 올린 게시물을 골라 광고로 낼 수 있어요.</p>
      <a class="btn pri" :href="snsUrl() + '/#/ads/new'">게시물 홍보하기</a>
    </div>
    <dialog ref="dialog" aria-labelledby="end-title">
      <h2 id="end-title">이 광고를 끝낼까요?</h2>
      <p class="sub">끝낸 광고는 다시 시작할 수 없어요. 잠깐 쉬려면 멈추기를 쓰세요.</p>
      <div><button class="btn" @click="dialog.close()">취소</button><button class="btn bad fill" @click="confirmEnd">광고 끝내기</button></div>
    </dialog>
  </section>
</template>
<style scoped>
.tabs { display: flex; gap: 28px; margin: 20px 0 0; box-shadow: inset 0 -1px var(--line); overflow-x: auto; }
.tabs a { min-height: 44px; display: flex; align-items: center; gap: 5px; border-bottom: 2px solid transparent; color: var(--muted); font-size: 15px; white-space: nowrap; }
.tabs [aria-current] { color: black; border-color: black; font-weight: 700; }
.alert { margin-top: 16px; }
.notice:not(:empty) { margin-top: 16px; padding: 12px 14px; border-radius: 8px; background: #eaf1ff; }
li { display: grid; grid-template-columns: auto minmax(0, 1fr) 110px 130px 210px; align-items: center; gap: 8px 16px; padding: 16px 0; border-bottom: 1px solid var(--soft); }
.name strong { font-size: 15px; }
.name .sub { font-size: 13px; }
.served { text-align: right; }
.served strong { font-size: 16px; }
.served span { margin-left: 3px; font-size: 13px; }
.actions { display: flex; justify-content: flex-end; gap: 8px; }
.why { grid-column: 2 / -1; padding: 12px 14px; border-radius: 8px; background: #fdf1f1; }
.why a { margin-left: 6px; color: var(--blue-dark); font-weight: 700; }
dialog { width: min(400px, calc(100% - 32px)); padding: 24px; border: 0; border-radius: 14px; }
dialog::backdrop { background: rgb(0 0 0 / .55); }
dialog .sub { margin: 8px 0 20px; }
dialog div { display: flex; justify-content: flex-end; gap: 8px; }
@media (max-width: 960px) {
  li { grid-template-columns: auto minmax(0, 1fr) auto; }
  .served { grid-column: 2; text-align: left; }
  .actions { grid-column: 2 / -1; justify-content: flex-start; }
}
</style>

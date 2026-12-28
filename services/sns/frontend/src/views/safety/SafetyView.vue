<script setup>
import { computed, nextTick, reactive, ref } from 'vue'
import { collectPages, otherName, people, safety, REPORT_REASONS } from '../../api/user'
import { useInfiniteScroll } from '../../composables/infinite'
import UserAvatar from '../../components/common/UserAvatar.vue'
import UserIcon from '../../components/common/UserIcon.vue'
import { REPORT_STATUS, TARGETS, actionTitle, appealView, formatDate } from './text'

// 설정 화면은 탭 하나만 골라 제목과 탭 없이 보여 준다.
const props = defineProps({ only: { type: String, default: '' } })
const reasons = Object.fromEntries(REPORT_REASONS)
const ICONS = { warn: 'warn', hide: 'hide', suspend: 'block', restore: 'restore', unsuspend: 'restore' }
const TABS = {
  '내 조치': { fetch: safety.myActions, icon: 'safety', title: '받은 조치가 없어요', text: '게시물이나 계정에 조치가 생기면 이유와 함께 여기에 표시돼요.' },
  '신고 내역': { fetch: safety.myReports, icon: 'flag', title: '신고한 내역이 없어요', text: '게시물의 ••• 메뉴에서 신고하면 처리 상태를 여기에서 볼 수 있어요.' },
  '차단한 계정': { fetch: people.blocks, icon: 'block', title: '차단한 계정이 없어요', text: '차단하면 서로의 글과 프로필이 보이지 않아요.' },
}
const tab = ref(props.only || '내 조치')
const lists = reactive(Object.fromEntries(Object.keys(TABS).map(label => [label, { items: null, cursor: null }])))
const list = computed(() => lists[tab.value])
// 결정 사유는 조치 목록이 아니라 이의제기 목록에 들어 있어 조치 번호로 이어 붙인다.
const decisions = ref({})
const loading = ref(false)
const failed = ref(false)
const error = ref('')
const appealing = ref(null)
const reason = ref('')
const busy = ref(false)

async function load(more = false) {
  const label = tab.value
  loading.value = true
  failed.value = false
  if (label === '내 조치' && !more) loadDecisions()
  try {
    const page = await TABS[label].fetch(more ? lists[label].cursor : undefined)
    lists[label].items = more ? [...lists[label].items, ...page.items] : page.items
    lists[label].cursor = page.next_cursor
  } catch {
    if (label === tab.value) failed.value = true
  } finally {
    if (label === tab.value) loading.value = false
  }
}
async function loadDecisions() {
  try {
    const appeals = await collectPages(safety.myAppeals)
    decisions.value = Object.fromEntries(appeals.map(item => [item.action_id, item.decision_note]))
  } catch {
    // 결정 사유를 못 불러와도 조치와 처리 상태는 그대로 보여 준다.
  }
}
function open(label) {
  tab.value = label
  error.value = ''
  appealing.value = null
  load()
}
const { sentinel } = useInfiniteScroll(() => {
  if (!loading.value && !failed.value && list.value.cursor) load(true)
}, loading)

async function startAppeal(id) {
  appealing.value = id
  reason.value = ''
  error.value = ''
  await nextTick()
  document.getElementById('appeal-reason')?.focus()
}
async function submitAppeal(action) {
  busy.value = true
  error.value = ''
  try {
    const appeal = await safety.appeal(action.action_id, reason.value.trim())
    action.appeal_status = appeal.status
    action.appealable = false
    appealing.value = null
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = false
  }
}
async function unblock(handle) {
  error.value = ''
  try {
    await people.block(handle, false)
    lists['차단한 계정'].items = lists['차단한 계정'].items.filter(item => item.handle !== handle)
  } catch (err) {
    error.value = err.message
  }
}
load()
</script>
<template>
  <section class="safety" :class="{ only }">
    <h1 v-if="!only">안전 센터</h1>
    <div v-if="!only" class="tabs">
      <button v-for="(_, label) in TABS" :key="label" :aria-pressed="tab === label" @click="open(label)">{{ label }}</button>
    </div>
    <p v-if="error && !appealing" role="alert">{{ error }}</p>

    <div v-if="!list.items && loading" class="loading" role="status" aria-label="불러오는 중">
      <div v-for="n in 3" :key="n" class="entry">
        <span class="skeleton round mark"></span>
        <div class="grow"><span class="skeleton line"></span><span class="skeleton line short"></span></div>
      </div>
    </div>
    <div v-else-if="!list.items && failed" class="blank">
      <h2>목록을 불러오지 못했어요</h2>
      <button class="secondary" @click="load()">다시 시도</button>
    </div>
    <div v-else-if="list.items && !list.items.length" class="blank">
      <span class="ring"><UserIcon :name="TABS[tab].icon" /></span>
      <h2>{{ TABS[tab].title }}</h2>
      <p>{{ TABS[tab].text }}</p>
    </div>

    <ul v-else-if="tab === '내 조치'">
      <li v-for="action in list.items" :key="action.action_id" class="entry">
        <span class="mark" :class="action.action_type"><UserIcon :name="ICONS[action.action_type] || 'safety'" /></span>
        <div class="grow">
          <h2>{{ actionTitle(action) }}</h2>
          <p class="meta">
            <time :datetime="action.created_at">{{ formatDate(action.created_at) }}</time>
            <a v-if="action.target_type === 'post'" :href="'#/post/' + action.target_id">게시물 보기</a>
          </p>
          <p v-if="action.expires_at" class="until">정지 기간: {{ formatDate(action.expires_at) }}까지</p>
          <dl><dt>사유</dt><dd>{{ action.reason }}</dd></dl>

          <div v-if="action.appeal_status" class="appeal" role="status">
            <b><i :class="{ open: appealView(action.appeal_status).open }"></i>{{ appealView(action.appeal_status).label }}</b>
            <p>{{ appealView(action.appeal_status).text }}</p>
            <dl v-if="decisions[action.action_id]"><dt>결정 사유</dt><dd>{{ decisions[action.action_id] }}</dd></dl>
          </div>
          <form v-else-if="appealing === action.action_id" @submit.prevent="submitAppeal(action)">
            <label for="appeal-reason">조치가 잘못됐다고 생각하는 이유</label>
            <textarea id="appeal-reason" v-model="reason" maxlength="1000" rows="4" required aria-describedby="appeal-help"></textarea>
            <p id="appeal-help" class="help"><span>이의제기는 조치마다 한 번만 할 수 있어요.</span><span>{{ reason.length }}/1,000</span></p>
            <p v-if="error" role="alert">{{ error }}</p>
            <div class="buttons">
              <button type="button" class="secondary" @click="appealing = null">취소</button>
              <button class="primary" :disabled="!reason.trim() || busy">{{ busy ? '보내는 중…' : '이의제기 보내기' }}</button>
            </div>
          </form>
          <button v-else-if="action.appealable" class="secondary" @click="startAppeal(action.action_id)">이의제기</button>
        </div>
      </li>
    </ul>

    <ul v-else-if="tab === '신고 내역'">
      <li v-for="item in list.items" :key="item.id" class="entry middle">
        <span class="mark"><UserIcon name="flag" /></span>
        <div class="grow">
          <h2>{{ TARGETS[item.target_type] }} 신고</h2>
          <p class="meta">{{ reasons[item.reason_code] || '기타' }} · <time :datetime="item.created_at">{{ formatDate(item.created_at) }}</time></p>
        </div>
        <span class="state" :class="{ done: item.resolved_at }">{{ REPORT_STATUS[item.status] || '처리 중' }}</span>
      </li>
    </ul>

    <ul v-else>
      <li v-for="user in list.items" :key="user.handle" class="entry middle">
        <UserAvatar :handle="user.handle" :name="user.nickname" :src="user.avatar_url || ''" />
        <div class="grow"><h2>{{ user.handle }}</h2><p v-if="otherName(user)" class="meta">{{ otherName(user) }}</p></div>
        <button class="secondary" :aria-label="user.handle + ' 차단 해제'" @click="unblock(user.handle)">차단 해제</button>
      </li>
    </ul>

    <div v-if="list.items && list.cursor" ref="sentinel" class="sentinel">
      <button v-if="failed" class="secondary" @click="load(true)">다시 시도</button>
      <span v-else-if="loading" class="spinner" role="status" aria-label="불러오는 중"></span>
    </div>
  </section>
</template>
<style scoped>
.safety { width: min(100%, 600px); margin: 24px auto; --size: 44px; }
.safety.only { margin: 0; }
.tabs { margin-top: 16px; }
[role=alert] { margin-top: 16px; }
ul { list-style: none; margin: 0; padding: 0; }
.entry { display: flex; gap: 12px; padding: 20px 0; border-bottom: 1px solid var(--line); }
.entry.middle { align-items: center; padding: 14px 0; }
.entry:last-child { border-bottom: 0; }
h2 { font-size: 15px; }
.meta { color: var(--muted); font-size: 13px; }
.meta a { margin-left: 8px; color: #000; font-weight: 700; }
.mark { flex: none; display: grid; place-items: center; width: 44px; height: 44px; border-radius: 50%; background: #efefef; }
.mark svg { width: 22px; height: 22px; }
.mark.warn { background: #fff2d8; color: #834f0e; }
.mark.suspend { background: #fde7ea; color: #9f1239; }
.mark:is(.restore, .unsuspend) { background: #e3f4ee; color: #0f4535; }
.until { margin-top: 8px; font-weight: 700; }
dl { display: grid; gap: 2px; margin: 12px 0 0; }
dt { color: var(--muted); font-size: 12px; }
dd { margin: 0; font-size: 15px; white-space: pre-wrap; }
.grow > .secondary { margin-top: 14px; min-height: 36px; }
.appeal { margin-top: 16px; padding: 14px 16px; border-radius: 12px; background: #f7f7f7; }
.appeal b { display: flex; align-items: center; gap: 8px; }
.appeal i { width: 8px; height: 8px; border-radius: 50%; background: #737373; }
.appeal i.open { background: var(--blue); }
.appeal p { color: #555; word-break: keep-all; text-wrap: pretty; }
form { display: grid; gap: 8px; margin-top: 16px; }
form label { font-weight: 700; }
.help { display: flex; justify-content: space-between; gap: 12px; color: var(--muted); font-size: 12px; }
.buttons { display: flex; justify-content: flex-end; gap: 8px; }
.state { flex: none; font-size: 13px; font-weight: 700; }
.state.done { color: var(--muted); }
.blank { display: grid; justify-items: center; gap: 8px; padding: 72px 24px; text-align: center; }
.blank h2 { font-size: 20px; }
.blank p { color: var(--muted); max-width: 320px; word-break: keep-all; text-wrap: balance; }
.ring { width: 80px; height: 80px; margin-bottom: 8px; border: 2px solid #000; border-radius: 50%; display: grid; place-items: center; }
.ring svg { width: 36px; height: 36px; stroke-width: 1.5; }
.line { width: 60%; height: 12px; margin: 6px 0; }
.short { width: 32%; }
</style>

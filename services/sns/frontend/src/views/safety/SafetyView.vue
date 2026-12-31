<script setup>
import { computed, nextTick, reactive, ref } from 'vue'
import { collectPages, otherName, people, posts, safety, REPORT_REASONS } from '../../api/user'
import { useInfiniteScroll } from '../../composables/infinite'
import { session } from '../../stores/session'
import PostMedia from '../../components/common/PostMedia.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'
import LoadFailed from '../../components/common/LoadFailed.vue'
import UserIcon from '../../components/common/UserIcon.vue'
import { REPORT_STATUS, TARGETS, actionSteps, actionTitle, appealView, formatDate, formatDay } from './text'

// 설정 화면이 제목을 보여 주고 이 화면은 고른 목록 하나만 그린다.
const props = defineProps({ only: { type: String, required: true } })
const reasons = Object.fromEntries(REPORT_REASONS)
const ICONS = { warn: 'warn', hide: 'hide', suspend: 'block', restore: 'restore', unsuspend: 'restore' }
const { fetch, ...empty } = {
  '내 조치': { fetch: safety.myActions, icon: 'safety', title: '계정에 문제가 없어요', text: '게시물이나 계정에 조치가 생기면 이유와 함께 여기에 표시돼요.' },
  '신고 내역': { fetch: safety.myReports, icon: 'flag', title: '신고한 내역이 없어요', text: '게시물의 ••• 메뉴에서 신고하면 처리 상태를 여기에서 볼 수 있어요.' },
  '차단한 계정': { fetch: people.blocks, icon: 'block', title: '차단한 계정이 없어요', text: '차단하면 서로의 글과 프로필이 보이지 않아요.' },
}[props.only]
const isActions = props.only === '내 조치'
const list = reactive({ items: null, cursor: null })
// 이의제기 날짜와 결정 사유는 이의제기 목록에 들어 있어 조치 번호로 이어 붙인다.
const appeals = ref({})
const previews = reactive({})
const opened = ref(null)
const loading = ref(false)
const failed = ref(false)
const error = ref('')
const appealing = ref(null)
const reason = ref('')
const busy = ref(false)
const suspended = computed(() => session.user?.status === 'suspended')

async function load(more = false) {
  loading.value = true
  failed.value = false
  if (isActions && !more) loadAppeals()
  try {
    const page = await fetch(more ? list.cursor : undefined)
    list.items = more ? [...list.items, ...page.items] : page.items
    list.cursor = page.next_cursor
    // 하나뿐이면 누르지 않아도 내용을 바로 보여 준다.
    if (isActions && !more && page.items.length === 1) toggle(page.items[0])
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}
async function loadAppeals() {
  try {
    const items = await collectPages(safety.myAppeals)
    appeals.value = Object.fromEntries(items.map(item => [item.action_id, item]))
  } catch {
    // 날짜와 결정 사유를 못 불러와도 조치와 처리 상태는 그대로 보여 준다.
  }
}
const { sentinel } = useInfiniteScroll(() => {
  if (!loading.value && !failed.value && list.cursor) load(true)
}, loading)

function toggle(action) {
  error.value = ''
  appealing.value = null
  opened.value = opened.value === action.action_id ? null : action.action_id
  if (opened.value && action.target_type === 'post') loadPreview(action.target_id)
}
async function loadPreview(id) {
  if (id in previews) return
  previews[id] = null
  try {
    previews[id] = await posts.get(id)
  } catch {
    previews[id] = false
  }
}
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
    appeals.value = { ...appeals.value, [action.action_id]: appeal }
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
    list.items = list.items.filter(item => item.handle !== handle)
  } catch (err) {
    error.value = err.message
  }
}
load()
</script>
<template>
  <section class="safety">
    <p v-if="error && !appealing" role="alert">{{ error }}</p>

    <div v-if="!list.items && loading" class="loading" role="status" aria-label="불러오는 중">
      <div v-for="n in 3" :key="n" class="entry">
        <span class="skeleton round mark"></span>
        <div class="grow"><span class="skeleton line"></span><span class="skeleton line short"></span></div>
      </div>
    </div>
    <LoadFailed v-else-if="!list.items" what="목록을" @retry="load()" />
    <div v-else-if="!list.items.length" class="blank">
      <span class="ring" :class="{ good: isActions }"><UserIcon :name="empty.icon" /></span>
      <h2>{{ empty.title }}</h2>
      <p>{{ empty.text }}</p>
    </div>

    <template v-else-if="isActions">
      <div class="summary" :class="{ bad: suspended }">
        <UserIcon :name="suspended ? 'block' : 'warn'" />
        <div>
          <h2>{{ suspended ? '계정 이용이 정지됐어요' : '조치를 받은 내역이 있어요' }}</h2>
          <p>아래에서 이유를 확인해 주세요. 잘못된 조치라고 생각하면 이의제기할 수 있어요.</p>
        </div>
      </div>
      <ul class="card">
        <li v-for="action in list.items" :key="action.action_id">
          <button type="button" class="head" :aria-expanded="opened === action.action_id" :aria-controls="'action-' + action.action_id" @click="toggle(action)">
            <span class="mark" :class="action.action_type"><UserIcon :name="ICONS[action.action_type] || 'safety'" /></span>
            <span class="grow">
              <b>{{ actionTitle(action) }}</b>
              <span class="meta"><time :datetime="action.created_at">{{ formatDay(action.created_at) }}</time><template v-if="action.appeal_status"> · {{ appealView(action.appeal_status).label }}</template></span>
            </span>
            <UserIcon name="chevron" class="chevron" />
          </button>
          <div v-if="opened === action.action_id" :id="'action-' + action.action_id" class="detail">
            <dl>
              <div v-if="action.target_type === 'post'">
                <dt>게시물</dt>
                <dd>
                  <a class="preview" :href="'#/post/' + action.target_id">
                    <span v-if="previews[action.target_id]" class="thumb"><PostMedia :post="previews[action.target_id]" thumbnail /></span>
                    <span class="grow"><span v-if="previews[action.target_id]" class="title">{{ previews[action.target_id].title }}</span><span class="meta">게시물 보기</span></span>
                  </a>
                </dd>
              </div>
              <div><dt>사유</dt><dd class="reason">{{ action.reason }}</dd></div>
              <div v-if="action.expires_at"><dt>정지 기간</dt><dd>{{ formatDate(action.expires_at) }}까지</dd></div>
            </dl>

            <section v-if="action.appeal_status">
              <h3>처리 과정</h3>
              <ol class="steps">
                <li v-for="step in actionSteps(action, appeals[action.action_id])" :key="step.label" :class="{ done: step.done }">
                  <b>{{ step.label }}</b>
                  <time v-if="step.at" class="meta" :datetime="step.at">{{ formatDate(step.at) }}</time>
                  <p v-if="step.text">{{ step.text }}</p>
                  <p v-if="step.note" class="note">{{ step.note }}</p>
                </li>
              </ol>
            </section>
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
            <button v-else-if="action.appealable" type="button" class="primary appeal" @click="startAppeal(action.action_id)">이의제기</button>
          </div>
        </li>
      </ul>
    </template>

    <ul v-else-if="only === '신고 내역'">
      <li v-for="item in list.items" :key="item.id" class="entry">
        <span class="mark"><UserIcon name="flag" /></span>
        <div class="grow">
          <h2>{{ TARGETS[item.target_type] }} 신고</h2>
          <p class="meta">{{ reasons[item.reason_code] || '기타' }} · <time :datetime="item.created_at">{{ formatDate(item.created_at) }}</time></p>
        </div>
        <span class="state" :class="{ done: item.resolved_at }">{{ REPORT_STATUS[item.status] || '처리 중' }}</span>
      </li>
    </ul>

    <ul v-else>
      <li v-for="user in list.items" :key="user.handle" class="entry">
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
.safety { --size: 44px; }
[role=alert] { margin-bottom: 16px; }
ul, ol { list-style: none; margin: 0; padding: 0; }
.entry { display: flex; align-items: center; gap: 12px; padding: 14px 0; border-bottom: 1px solid var(--line); }
.entry:last-child { border-bottom: 0; }
h2 { font-size: 15px; }
.meta { color: var(--muted); font-size: 13px; }
.mark { flex: none; display: grid; place-items: center; width: 44px; height: 44px; border-radius: 50%; background: #efefef; }
.mark svg { width: 22px; height: 22px; }
.mark.warn { background: #fff2d8; color: #834f0e; }
.mark.suspend { background: #fde7ea; color: #9f1239; }
.mark:is(.restore, .unsuspend) { background: #e3f4ee; color: #0f4535; }
.state { flex: none; font-size: 13px; font-weight: 700; }
.state.done { color: var(--muted); }

.card { border: 1px solid var(--line); border-radius: 16px; }
.card > li + li { border-top: 1px solid #efefef; }
.head { display: flex; align-items: center; gap: 12px; width: 100%; padding: 16px; border-radius: 16px; text-align: left; }
.head:hover { opacity: 1; background: #fafafa; }
.head b, .head .meta { display: block; }
.head b { font-size: 15px; }
.chevron { flex: none; width: 20px; height: 20px; color: var(--muted); transition: transform .2s var(--ease-out); }
[aria-expanded=true] > .chevron { transform: rotate(180deg); }
/* 넓으면 왼쪽에 조치 내용, 오른쪽에 처리 과정을 나란히 둔다. 작은 제목과 내용은 제목 글자와 같은 선에서 시작한다. */
.detail { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 28px 40px; align-items: start; margin: 0 16px 0 72px; padding: 20px 0 28px; border-top: 1px solid #efefef; }
.detail > form { grid-column: 1 / -1; }
dl { display: grid; grid-template-columns: minmax(0, 1fr); gap: 24px; min-width: 0; margin: 0; }
dt, h3 { margin-bottom: 8px; color: var(--muted); font-size: 13px; font-weight: 500; line-height: 20px; }
dd { margin: 0; font-size: 15px; line-height: 24px; }
.reason { white-space: pre-wrap; word-break: keep-all; text-wrap: pretty; }
.preview { display: flex; align-items: center; gap: 14px; }
.preview .title { display: block; overflow: hidden; font-weight: 500; text-overflow: ellipsis; white-space: nowrap; }
.preview .meta { display: block; line-height: 20px; }
.thumb { flex: none; width: 56px; height: 56px; overflow: hidden; border-radius: 8px; }
.thumb :deep(.media) { width: 56px; height: 56px; min-height: 0; }
/* 글만 있는 게시물은 글자가 중간에서 잘리지 않게 두 줄까지만 보여 준다. */
.thumb :deep(strong) { display: -webkit-box; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; padding: 0; margin: 0 7px; font-size: 10px; line-height: 14px; word-break: break-all; }

/* 받은 날 → 이의제기 → 결과. 아직 끝나지 않은 단계는 파란 고리로 표시한다. */
.steps li { position: relative; padding: 0 0 24px 28px; }
.steps li:last-child { padding-bottom: 0; }
.steps li::before { content: ''; position: absolute; left: 0; top: 5px; box-sizing: border-box; width: 14px; height: 14px; border: 4px solid var(--blue); border-radius: 50%; background: white; }
.steps li.done::before { border-color: #000; background: #000; }
.steps li:not(:last-child)::after { content: ''; position: absolute; left: 6px; top: 24px; bottom: 0; width: 2px; background: var(--line); }
.steps b { display: block; font-size: 15px; font-weight: 500; line-height: 24px; }
.steps .meta { display: block; line-height: 20px; }
.steps p { color: #555; font-size: 13px; line-height: 20px; word-break: keep-all; text-wrap: pretty; }
.steps .note { margin-top: 10px; padding: 10px 14px; border-radius: 12px; background: #f7f7f7; color: #000; white-space: pre-wrap; }

form { display: grid; gap: 8px; }
form label { font-weight: 700; }
form textarea { border-radius: 12px; }
.help { display: flex; justify-content: space-between; gap: 12px; color: var(--muted); font-size: 12px; }
.buttons { display: flex; justify-content: flex-end; gap: 8px; }
.appeal { justify-self: end; align-self: end; }

.blank { display: grid; justify-items: center; gap: 8px; padding: 72px 24px; text-align: center; }
.blank h2 { font-size: 20px; }
.blank p { color: var(--muted); max-width: 320px; word-break: keep-all; text-wrap: balance; }
.ring { width: 80px; height: 80px; margin-bottom: 8px; border-radius: 50%; background: #f3f5f7; display: grid; place-items: center; }
.ring svg { width: 36px; height: 36px; stroke-width: 1.5; }
.ring.good { background: #e8f5ee; color: #13714e; }
.summary { display: flex; gap: 14px; margin-bottom: 24px; padding: 18px 20px; border-radius: 16px; background: #fff7e8; color: #834f0e; }
.summary.bad { background: #fdeff1; color: #9f1239; }
.summary svg { flex: none; }
.summary h2 { font-size: 16px; }
.summary p { color: #444; word-break: keep-all; text-wrap: pretty; }
.line { width: 60%; height: 12px; margin: 6px 0; }
.short { width: 32%; }
@media (max-width: 720px) { .detail { margin: 0 16px; padding: 16px 0 20px; } .appeal { justify-self: stretch; min-height: 44px; } }
@media (prefers-reduced-motion: reduce) { .chevron { transition: none; } }
</style>

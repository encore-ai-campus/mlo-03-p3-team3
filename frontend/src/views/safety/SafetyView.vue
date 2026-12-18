<script setup>
import { ref } from 'vue'
import { people, safety, REPORT_REASONS } from '../../api/user'
import UserIcon from '../../components/common/UserIcon.vue'

const ACTIONS = { warn: '경고', hide: '숨김', suspend: '이용 정지', restore: '복원', unsuspend: '정지 해제' }
const TARGETS = { post: '게시물', comment: '댓글', user: '계정' }
const STATUS = { received: '접수됨', pending: '검토 대기', in_review: '검토 중', actioned: '조치 완료', dismissed: '조치 없음', upheld: '원래 조치 유지', reversed: '조치 취소' }
const reasons = Object.fromEntries(REPORT_REASONS)
const tab = ref('내 조치')
const actions = ref(null)
const reports = ref(null)
const blocks = ref(null)
const appealing = ref(null)
const reason = ref('')
const error = ref('')

async function load(label) {
  tab.value = label
  error.value = ''
  try {
    if (label === '내 조치') actions.value = (await safety.myActions()).items
    else if (label === '신고 내역') reports.value = (await safety.myReports()).items
    else blocks.value = (await people.blocks()).items
  } catch (err) {
    error.value = err.message
  }
}
async function submitAppeal(action) {
  try {
    await safety.appeal(action.action_id, reason.value.trim())
    appealing.value = null
    reason.value = ''
    await load('내 조치')
  } catch (err) {
    error.value = err.message
  }
}
async function unblock(handle) {
  try {
    await people.block(handle, false)
    blocks.value = blocks.value.filter(item => item.handle !== handle)
  } catch (err) {
    error.value = err.message
  }
}
const date = value => new Date(value).toLocaleString('ko-KR', { month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit' })
load('내 조치')
</script>
<template>
  <section class="center stack">
    <header class="row">
      <UserIcon name="safety" />
      <div><h1>안전 센터</h1>
        <p>내 계정에 내려진 조치, 내가 한 신고, 차단한 계정을 한곳에서 확인해요.</p>
      </div>
    </header>
    <div class="tabs">
      <button v-for="label in ['내 조치','신고 내역','차단한 계정']" :key="label" :aria-pressed="tab === label" @click="load(label)">{{ label }}</button>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="tab === '내 조치'">
      <div v-for="action in actions || []" :key="action.action_id" class="stack action">
        <small><b>{{ TARGETS[action.target_type] }} {{ ACTIONS[action.action_type] || action.action_type }}</b> {{ date(action.created_at) }}{{ action.expires_at ? ' · ' + date(action.expires_at) + '까지' : '' }}</small>
        <p>{{ action.reason }}</p>
        <p v-if="action.appeal_status" role="status">이의제기 {{ STATUS[action.appeal_status] || action.appeal_status }}</p>
        <form v-else-if="appealing === action.action_id" class="stack" @submit.prevent="submitAppeal(action)">
          <label>이의제기 사유<textarea v-model="reason" maxlength="1000" required></textarea></label>
          <button class="primary" :disabled="!reason.trim()">제출</button>
          <button type="button" @click="appealing = null">취소</button>
        </form>
        <button v-else-if="action.appealable" class="primary" @click="appealing = action.action_id; reason = ''">이의제기</button>
      </div>
      <p v-if="actions && !actions.length">내 계정에 내려진 조치가 없어요.</p>
    </template>
    <template v-else-if="tab === '신고 내역'">
      <p v-for="item in reports || []" :key="item.id">
        {{ TARGETS[item.target_type] }} · {{ reasons[item.reason_code] || item.reason_code }} · {{ STATUS[item.status] || item.status }} <small>{{ date(item.created_at) }}</small>
      </p>
      <p v-if="reports && !reports.length">아직 신고한 내역이 없어요.</p>
    </template>
    <template v-else>
      <div v-for="user in blocks || []" :key="user.handle" class="row">
        <b class="grow">{{ user.handle }} · {{ user.nickname }}</b><button class="secondary" @click="unblock(user.handle)">차단 해제</button>
      </div>
      <p v-if="blocks && !blocks.length">차단한 계정이 없어요.</p>
    </template>
  </section>
</template>
<style scoped>
.action { padding: 24px; border: 1px solid var(--line); border-radius: 12px; }
header svg { width: 52px; height: 52px; padding: 13px; border-radius: 14px; color: var(--blue); background: #e8eeff; flex: none; }
header p { color: var(--muted); }
.action small b { padding: 4px 10px; background: #fff2d8; color: #834f0e; border-radius: 16px; }
.action > button { justify-self: end; }
blockquote { background: #fafafa; padding: 16px; margin: 0; }
</style>

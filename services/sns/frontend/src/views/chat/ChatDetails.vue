<script setup>
import { computed, ref } from 'vue'
import { otherName, people, REPORT_REASONS, safety } from '../../api/user'
import { useEscape } from '../../composables/escape'
import UserAvatar from '../../components/common/UserAvatar.vue'
import UserIcon from '../../components/common/UserIcon.vue'

// 대화 옆에 여는 상세 정보. 좁은 화면에서는 대화 자리를 대신한다.
const props = defineProps({
  room: { type: Object, required: true },
  me: { type: String, required: true },
  pending: Boolean,
  error: { type: String, default: '' },
})
const emit = defineEmits(['close', 'invite', 'leave', 'remove'])
const direct = computed(() => props.room.kind === 'direct')
// 1:1 대화에서는 상대만 보여 준다.
const members = computed(() => props.room.members.filter(member => member.state !== 'left' && !(direct.value && member.user.handle === props.me)))
const other = computed(() => direct.value ? members.value[0]?.user.handle : '')
// 차단 여부를 알기 전에는 차단 버튼을 보여 주지 않는다.
const blocked = ref(null)
const reporting = ref(false)
const notice = ref('')
const failure = ref('')
const busy = ref(false)

if (other.value) people.profile(other.value).then(user => { blocked.value = user.blocked_by_me }).catch(() => {})
useEscape(() => { reporting.value = false })

async function toggleBlock() {
  const on = !blocked.value
  if (on && !window.confirm(`${other.value}님을 차단할까요? 서로 팔로우가 해제되고 글과 프로필이 보이지 않아요.`)) return
  busy.value = true
  failure.value = ''
  try {
    await people.block(other.value, on)
    blocked.value = on
    notice.value = on ? '차단했어요.' : '차단을 해제했어요.'
  } catch (err) {
    failure.value = err.message
  } finally {
    busy.value = false
  }
}
async function report(reason) {
  reporting.value = false
  failure.value = ''
  try {
    await safety.report({ target_type: 'user', target_handle: other.value, reason_code: reason })
    notice.value = '신고해 주셔서 감사합니다.'
  } catch (err) {
    if (err.status === 409) notice.value = '이미 신고한 회원이에요.'
    else failure.value = err.message
  }
}
</script>

<template>
  <section class="details" aria-label="상세 정보">
    <header class="row">
      <h2 class="grow">상세 정보</h2>
      <button type="button" aria-label="상세 정보 닫기" @click="emit('close')"><UserIcon name="close" /></button>
    </header>
    <div class="members">
      <h3>멤버{{ direct ? '' : ` ${members.length}명` }}</h3>
      <a v-for="member in members" :key="member.user.handle" class="row member" :href="'#/profile/' + member.user.handle">
        <UserAvatar :handle="member.user.handle" :name="member.user.nickname" :src="member.user.avatar_url || ''" />
        <span class="grow"><b>{{ member.user.nickname }}{{ member.user.handle === me ? ' (나)' : '' }}</b><small v-if="otherName(member.user)">{{ member.user.handle }}</small></span>
        <small v-if="member.state === 'invited'">초대됨</small>
      </a>
      <button v-if="!direct && room.state === 'joined'" type="button" class="row invite" @click="emit('invite')"><span>+</span>사람 초대하기</button>
    </div>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <p v-if="failure || error" role="alert">{{ failure || error }}</p>
    <div class="actions">
      <button v-if="other && blocked !== null" type="button" :disabled="busy" @click="toggleBlock">{{ blocked ? '차단 해제' : '차단' }}</button>
      <button v-if="other" type="button" class="danger" @click="reporting = true">신고</button>
      <button v-if="room.can_delete" type="button" class="danger" :disabled="pending" @click="emit('remove')">대화방 삭제</button>
      <button type="button" class="danger" @click="emit('leave')">대화방 나가기</button>
    </div>
    <div v-if="reporting" class="shade" @click.self="reporting = false">
      <section class="dialog" role="dialog" aria-modal="true" aria-label="신고">
        <h2>신고</h2>
        <p>신고하는 이유를 선택해 주세요.</p>
        <button v-for="[code, label] in REPORT_REASONS" :key="code" type="button" @click="report(code)">{{ label }}</button>
        <button type="button" class="secondary" @click="reporting = false">닫기</button>
      </section>
    </div>
  </section>
</template>

<style scoped>
.details { display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: auto; background: white; }
header { flex: none; min-height: 76px; padding: 10px 12px 10px 24px; border-bottom: 1px solid var(--line); }
h2 { font-size: 18px; }
h3 { padding: 0 24px 8px; font-size: 14px; }
.members { flex: 1; padding: 20px 0; }
.member { --size: 48px; gap: 12px; padding: 8px 24px; }
.member:hover { opacity: 1; background: #f5f5f5; }
.member small { display: block; }
.invite { gap: 12px; padding: 8px 24px; color: var(--blue); font-weight: 700; }
.invite span { display: grid; place-items: center; width: 48px; height: 48px; border: 1px solid var(--line); border-radius: 50%; font-size: 22px; }
.notice { padding: 8px 24px; color: var(--muted); font-size: 13px; }
[role=alert] { margin: 0 24px 12px; }
.actions { flex: none; display: grid; padding: 12px 0; border-top: 1px solid var(--line); }
.actions button { min-height: 44px; padding: 0 24px; text-align: left; font-size: 15px; }
.actions button:hover { opacity: 1; background: #f5f5f5; }
</style>

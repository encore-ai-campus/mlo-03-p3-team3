<script setup>
import { computed, ref } from 'vue'
import { otherName, people, safety, REPORT_REASONS } from '../../api/user'
import { isMuted, muteRoom } from '../../stores/session'
import UserAvatar from '../../components/common/UserAvatar.vue'
import UserIcon from '../../components/common/UserIcon.vue'

const props = defineProps({ room: { type: Object, required: true }, me: { type: String, required: true }, pending: Boolean, error: { type: String, default: '' } })
const emit = defineEmits(['close', 'muted', 'invite', 'blocked', 'leave', 'remove'])
const direct = computed(() => props.room.kind === 'direct')
// 1:1 대화는 상대만, 그룹은 나까지 보여 준다.
const members = computed(() => props.room.members.filter(member => member.state !== 'left' && (!direct.value || member.user.handle !== props.me)))
const other = computed(() => props.room.members.find(member => member.user.handle !== props.me)?.user)
const menu = ref(null)
const kind = ref('')
const busy = ref(false)
const failed = ref('')
const done = ref('')

function mute(event) {
  muteRoom(props.room.id, event.target.checked)
  emit('muted')
}
function open(name) {
  kind.value = name
  failed.value = done.value = ''
  menu.value.showModal()
}
async function run(action) {
  busy.value = true
  failed.value = ''
  try {
    await action()
  } catch (err) {
    failed.value = err.message
  } finally {
    busy.value = false
  }
}
const block = () => run(async () => {
  await people.block(other.value.handle, true)
  menu.value.close()
  emit('blocked')
})
const report = reason => run(async () => {
  try {
    await safety.report({ target_type: 'user', target_handle: other.value.handle, reason_code: reason })
    done.value = '신고해 주셔서 감사합니다. 처리 상태는 설정의 신고 내역에서 볼 수 있어요.'
  } catch (err) {
    if (err.status !== 409) throw err
    done.value = '이미 신고한 계정이에요.'
  }
})
</script>

<template>
  <aside class="info" aria-label="상세 정보">
    <header class="row">
      <button type="button" class="back" aria-label="대화로 돌아가기" @click="emit('close')"><UserIcon name="back" /></button>
      <h2>상세 정보</h2>
    </header>
    <label v-if="room.state === 'joined'" class="row mute">
      <UserIcon :name="isMuted(room.id) ? 'bellOff' : 'bell'" /><span class="grow">메시지 알림 해제</span>
      <input class="switch" type="checkbox" role="switch" :checked="isMuted(room.id)" @change="mute">
    </label>
    <div class="members">
      <h3>멤버<template v-if="!direct"> {{ members.length }}명</template></h3>
      <a v-for="member in members" :key="member.user.handle" class="row member" :href="'#/profile/' + member.user.handle">
        <UserAvatar :handle="member.user.handle" :name="member.user.nickname" :src="member.user.avatar_url || ''" />
        <span class="grow"><b>{{ member.user.nickname || member.user.handle }}{{ member.user.handle === me ? ' (나)' : '' }}</b><small v-if="otherName(member.user)">{{ member.user.handle }}</small></span>
        <small v-if="member.state === 'invited'">초대됨</small>
      </a>
      <button v-if="!direct && room.state === 'joined'" type="button" class="row member invite" @click="emit('invite')"><span>+</span>사람 초대하기</button>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="actions">
      <template v-if="direct && other">
        <button type="button" @click="open('block')">차단</button>
        <button type="button" class="danger" @click="open('report')">신고</button>
      </template>
      <button v-if="room.can_delete" type="button" class="danger" :disabled="pending" @click="emit('remove')">대화방 삭제</button>
      <button type="button" class="danger" @click="emit('leave')">대화방 나가기</button>
    </div>
    <dialog ref="menu" aria-labelledby="room-menu-title" @click.self="menu.close()">
      <template v-if="kind === 'block'">
        <h2 id="room-menu-title">{{ other?.handle }}님을 차단할까요?</h2>
        <p>서로 팔로우가 해제되고 글과 프로필이 보이지 않아요.</p>
        <button type="button" class="danger strong" :disabled="busy" @click="block">차단</button>
      </template>
      <template v-else>
        <h2 id="room-menu-title">신고</h2>
        <p :role="done ? 'status' : null">{{ done || '신고하는 이유를 선택해 주세요.' }}</p>
        <template v-if="!done"><button v-for="[code, label] in REPORT_REASONS" :key="code" type="button" :disabled="busy" @click="report(code)">{{ label }}</button></template>
      </template>
      <p v-if="failed" class="danger" role="status">{{ failed }}</p>
      <button type="button" @click="menu.close()">{{ done ? '닫기' : '취소' }}</button>
    </dialog>
  </aside>
</template>

<style scoped>
.info { display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow-y: auto; background: white; }
header { flex: none; min-height: 76px; padding: 10px 24px; border-bottom: 1px solid var(--line); }
header h2 { font-size: 20px; }
.back { margin-left: -8px; }
.mute { flex: none; gap: 14px; padding: 16px 24px; border-bottom: 1px solid var(--line); font-size: 15px; cursor: pointer; }
.members { flex: 1 0 auto; padding: 20px 0; }
h3 { padding: 0 24px 8px; font-size: 16px; }
.member { --size: 56px; width: 100%; padding: 8px 24px; text-align: left; }
.member:hover { opacity: 1; background: #f7f7f7; }
.member b, .member .grow small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.member .grow small { font-size: 14px; }
.invite { color: var(--blue); font-weight: 700; }
.invite span { width: 56px; height: 56px; border: 1px solid var(--line); border-radius: 50%; display: grid; place-items: center; font-size: 24px; font-weight: 400; }
.info > [role=alert] { margin: 0 24px 16px; }
.actions { flex: none; padding: 8px 0; border-top: 1px solid var(--line); }
.actions button { display: block; width: 100%; min-height: 48px; padding: 0 24px; text-align: left; font-size: 15px; }
.actions button:hover { opacity: 1; background: #f7f7f7; }
.actions button:focus-visible, .member:focus-visible { outline-offset: -4px; }
dialog { width: min(400px, calc(100% - 28px)); padding: 0; border: 0; border-radius: 20px; text-align: center; color: inherit; }
dialog::backdrop { background: #0009; }
dialog h2 { padding: 28px 16px 4px; }
dialog p { padding: 0 24px 24px; color: var(--muted); }
dialog p.danger { padding: 12px 24px; color: var(--error); }
dialog button { display: block; width: 100%; min-height: 48px; border-top: 1px solid var(--line); }
dialog button:focus-visible { outline-offset: -4px; }
.strong { font-weight: 700; }
/* 나란히 보일 때는 오류를 대화 쪽에서 보여 준다. */
@media (min-width: 1200px) { .back, .info > [role=alert] { display: none; } }
@media (max-width: 720px) { header { padding: 8px 16px; } }
</style>

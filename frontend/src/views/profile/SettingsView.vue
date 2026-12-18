<script setup>
import { ref } from 'vue'
import { auth, discovery, people } from '../../api/user'
import { session } from '../../stores/session'
import UserAvatar from '../../components/common/UserAvatar.vue'

const emit = defineEmits(['logout'])
const TABS = ['프로필 편집', '비밀번호 변경', '알림', '로그인한 기기', '계정 탈퇴']
const ALERT_TYPES = { comment: '댓글', like: '좋아요', follow: '새 팔로워', invite: '그룹 대화 초대' }
const tab = ref('프로필 편집')
const nickname = ref(session.user.nickname)
const bio = ref('')
const current = ref('')
const password = ref('')
const repeat = ref('')
const alerts = ref(null)
const notice = ref('')
const error = ref('')
const busy = ref(false)

people.profile(session.user.handle).then(profile => { bio.value = profile.bio }).catch(() => {})

function choose(label) {
  tab.value = label
  error.value = notice.value = ''
  if (label === '알림' && !alerts.value) {
    discovery.notificationSettings().then(data => { alerts.value = data }).catch(err => { error.value = err.message })
  }
}
async function run(action, message) {
  error.value = notice.value = ''
  busy.value = true
  try {
    await action()
    notice.value = message
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = false
  }
}
function save() {
  run(async () => {
    const profile = await people.updateProfile({ nickname: nickname.value.trim(), bio: bio.value.trim() })
    session.user.nickname = profile.nickname
  }, '프로필을 저장했어요.')
}
function updatePassword() {
  if (password.value !== repeat.value) {
    error.value = '새 비밀번호가 일치하지 않아요.'
    return
  }
  run(async () => {
    await auth.changePassword(current.value, password.value)
    current.value = password.value = repeat.value = ''
  }, '비밀번호를 변경했어요.')
}
function toggleAlert(type) {
  const enabled = !alerts.value[type]
  run(async () => { alerts.value = await discovery.saveNotificationSettings({ [type]: enabled }) }, '알림 설정을 저장했어요.')
}
async function leave() {
  if (!window.confirm('계정을 탈퇴할까요? 탈퇴하면 로그인할 수 없고 프로필이 더 이상 보이지 않아요.')) return
  await run(() => auth.withdraw(), '')
  if (!error.value) {
    session.user = null
    location.hash = '/login'
  }
}
</script>
<template>
  <section class="settings-page">
    <div class="settings-grid">
      <div class="choices">
        <h1>설정</h1>
        <button v-for="label in TABS" :key="label" :aria-pressed="tab === label" @click="choose(label)">{{ label }}</button>
        <a href="#/safety">안전 센터</a>
        <button @click="emit('logout')">로그아웃</button>
      </div>
      <div class="stack pane">
        <h2>{{ tab }}</h2>
        <form v-if="tab === '프로필 편집'" class="stack" @submit.prevent="save">
          <div class="row">
            <UserAvatar :handle="session.user.handle" :name="session.user.nickname" />
            <b class="grow">{{ session.user.handle }}</b>
          </div>
          <label>이름<input v-model="nickname" maxlength="30" required></label>
          <label>소개<textarea v-model="bio" maxlength="160" rows="4"></textarea>{{ bio.length }}/160</label>
          <small>이메일은 다른 사람에게 보이지 않아요. 프로필 사진은 이미지 저장소가 준비되면 바꿀 수 있어요.</small>
          <button class="primary" :disabled="busy || !nickname.trim()">저장</button>
        </form>
        <form v-if="tab === '비밀번호 변경'" class="stack" @submit.prevent="updatePassword">
          <label>현재 비밀번호<input v-model="current" type="password" autocomplete="current-password" required></label>
          <label>새 비밀번호<input v-model="password" type="password" autocomplete="new-password" minlength="8" maxlength="64" required></label>
          <label>새 비밀번호 확인<input v-model="repeat" type="password" autocomplete="new-password" required></label>
          <button class="primary" :disabled="busy">비밀번호 변경</button>
        </form>
        <template v-if="tab === '알림'">
          <p>받고 싶은 알림만 켜 두세요. 운영 조치 안내는 끌 수 없어요.</p>
          <p v-if="!alerts && !error" class="muted">불러오는 중…</p>
          <label v-for="(label, type) in alerts ? ALERT_TYPES : {}" :key="type" class="row">
            <input type="checkbox" :checked="alerts[type]" :disabled="busy" @change="toggleAlert(type)"> {{ label }}
          </label>
        </template>
        <template v-if="tab === '로그인한 기기'">
          <p>모르는 기기가 있으면 로그아웃하고 비밀번호를 바꿔 주세요.</p>
          <div class="row session">
            <strong class="grow">웹 브라우저 · 이 기기</strong>
            <span>현재 기기</span>
          </div>
          <button class="danger" @click="emit('logout')">현재 기기 로그아웃</button>
        </template>
        <template v-if="tab === '계정 탈퇴'">
          <p>탈퇴하면 다시 로그인할 수 없고, 프로필과 팔로우 관계가 사라져요.</p>
          <button class="danger" :disabled="busy" @click="leave">계정 탈퇴</button>
        </template>
        <p v-if="error" role="alert">{{ error }}</p>
        <p v-if="notice" role="status">{{ notice }}</p>
      </div>
    </div>
  </section>
</template>
<style scoped>
.settings-page { margin: -20px -24px -64px; }
.settings-grid { display: grid; grid-template-columns: minmax(230px,300px) minmax(0,700px); min-height: 100dvh; }
.choices { display: grid; align-content: start; gap: 4px; border-right: 1px solid var(--line); padding: 36px 16px; }
.pane { padding: 40px 48px; }
.pane h2 { font-size: 22px; }
.session { border: 1px solid var(--line); border-radius: 12px; padding: 20px; }
.session span { color: #13714e; }
.danger { justify-self: start; font-weight: bold; }
.choices > * { text-align: left; padding: 12px; border-radius: 8px; }
.choices [aria-pressed=true] { font-weight: bold; background: #efefef; }
img { border-radius: 50%; }
@media(max-width: 720px) {
  .settings-page { margin: 0; }
  .settings-grid { grid-template-columns: 1fr; align-content: start; }
  .choices { display: flex; flex-wrap: wrap; border: none; padding: 0; }
  .choices h1 { width: 100%; }
  .pane { padding: 20px 12px; }
}
</style>

<script setup>
import { computed, onUnmounted, ref, watch } from 'vue'
import { auth, discovery, media, people } from '../../api/user'
import { session } from '../../stores/session'
import UserAvatar from '../../components/common/UserAvatar.vue'

const props = defineProps({ section: { type: String, default: '' } })
const emit = defineEmits(['logout'])
const SECTIONS = {
  profile: '프로필 편집',
  password: '비밀번호 변경',
  notifications: '알림',
  devices: '로그인한 기기',
  withdraw: '계정 탈퇴',
}
const ALERT_TYPES = { comment: '댓글', mention: '언급', like: '좋아요', follow: '새 팔로워', invite: '그룹 대화 초대' }
const section = computed(() => Object.hasOwn(SECTIONS, props.section) ? props.section : '')
const heading = ref(null)
const nickname = ref(session.user.nickname)
const bio = ref('')
const avatarUrl = ref(session.user.avatar_url || '')
const photoChange = ref(null)
const avatarPreview = computed(() => photoChange.value?.previewUrl ?? avatarUrl.value)
const current = ref('')
const password = ref('')
const repeat = ref('')
const alerts = ref(null)
const notice = ref('')
const error = ref('')
const busy = ref(false)
const profileLoaded = ref(false)
const loading = ref(false)
const loadError = ref('')
const retry = ref(0)
let unmounted = false

onUnmounted(() => {
  unmounted = true
  if (!busy.value) discardPhotoChange()
})

watch(section, () => heading.value?.focus(), { flush: 'post' })
watch([section, retry], async ([id], _, onCleanup) => {
  notice.value = error.value = loadError.value = ''
  const loadProfile = id === 'profile' && !profileLoaded.value
  const loadAlerts = id === 'notifications' && !alerts.value
  loading.value = loadProfile || loadAlerts
  if (!loading.value) return

  let currentRequest = true
  onCleanup(() => { currentRequest = false })
  try {
    if (loadProfile) {
      const profile = await people.profile(session.user.handle)
      if (!currentRequest) return
      nickname.value = profile.nickname
      bio.value = profile.bio ?? ''
      avatarUrl.value = profile.avatar_url || ''
      profileLoaded.value = true
    } else {
      const settings = await discovery.notificationSettings()
      if (currentRequest) alerts.value = settings
    }
  } catch (err) {
    if (currentRequest) loadError.value = err.message
  } finally {
    if (currentRequest) loading.value = false
  }
}, { immediate: true })

async function run(action, message) {
  if (busy.value) return false
  error.value = notice.value = ''
  busy.value = true
  const currentSection = section.value
  try {
    await action()
    if (section.value === currentSection) notice.value = message
    return true
  } catch (err) {
    if (section.value === currentSection) error.value = err.message
    return false
  } finally {
    busy.value = false
    if (unmounted) discardPhotoChange()
  }
}
function discardPhotoChange() {
  const change = photoChange.value
  photoChange.value = null
  if (change?.previewUrl) URL.revokeObjectURL(change.previewUrl)
  if (change?.mediaId) void media.remove(change.mediaId).catch(() => {})
}

function selectPhoto(event) {
  const file = event.target.files?.[0]
  if (!file) return
  event.target.value = ''
  if (file.size > 5 * 1024 * 1024) {
    error.value = '프로필 사진은 5MB 이하로 선택해 주세요.'
    notice.value = ''
    return
  }
  discardPhotoChange()
  photoChange.value = { file, previewUrl: URL.createObjectURL(file), mediaId: null }
  error.value = notice.value = ''
}

function removePhoto() {
  discardPhotoChange()
  if (avatarUrl.value) photoChange.value = { file: null, previewUrl: '', mediaId: null }
  error.value = notice.value = ''
}

function save() {
  run(async () => {
    const body = { nickname: nickname.value.trim(), bio: bio.value.trim() }
    const change = photoChange.value
    if (change) {
      if (change.file) change.mediaId ??= (await media.upload(change.file, 'profile')).id
      body.avatar_media_id = change.mediaId
    }
    const profile = await people.updateProfile(body)
    avatarUrl.value = profile.avatar_url || ''
    if (session.user?.handle === profile.handle) {
      session.user.nickname = profile.nickname
      session.user.avatar_url = profile.avatar_url
    }
    if (change) change.mediaId = null
    discardPhotoChange()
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
  if (await run(() => auth.withdraw(), '')) {
    session.user = null
    location.hash = '/login'
  }
}
</script>
<template>
  <section class="settings-page">
    <a v-if="section" class="back-link" href="#/settings"><span aria-hidden="true">←</span> 설정 목록</a>
    <h1 ref="heading" tabindex="-1">{{ section ? SECTIONS[section] : '설정' }}</h1>
    <template v-if="!section">
      <nav class="settings-menu" aria-label="설정 항목">
        <a v-for="(label, id) in SECTIONS" :key="id" :href="'#/settings/' + id">
          {{ label }}<span aria-hidden="true">›</span>
        </a>
        <a href="#/safety">안전 센터<span aria-hidden="true">›</span></a>
      </nav>
      <button class="logout danger" type="button" @click="emit('logout')">로그아웃</button>
    </template>
    <div v-else class="stack pane">
      <p v-if="loading" class="muted" role="status">불러오는 중…</p>
      <template v-else-if="loadError">
        <p role="alert">{{ loadError }}</p>
        <button class="secondary retry" type="button" @click="retry++">다시 시도</button>
      </template>
      <form v-else-if="section === 'profile'" class="stack" @submit.prevent="save">
        <div class="row">
          <UserAvatar class="profile-avatar" :handle="session.user.handle" :name="nickname" :src="avatarPreview" />
          <b class="grow">{{ session.user.handle }}</b>
        </div>
        <label>프로필 사진
          <input type="file" accept="image/jpeg,image/png,image/webp" aria-describedby="profile-photo-hint" :disabled="busy" @change="selectPhoto">
        </label>
        <small id="profile-photo-hint" class="muted">JPG, PNG, WebP · 최대 5MB</small>
        <button v-if="photoChange?.file" class="secondary photo-action" type="button" :disabled="busy" @click="discardPhotoChange">선택 취소</button>
        <button v-else-if="photoChange" class="secondary photo-action" type="button" :disabled="busy" @click="discardPhotoChange">제거 취소</button>
        <button v-else-if="avatarUrl" class="secondary photo-action" type="button" :disabled="busy" @click="removePhoto">사진 제거</button>
        <label>이름<input v-model="nickname" maxlength="30" required :disabled="busy"></label>
        <label>소개<textarea v-model="bio" maxlength="160" rows="4" :disabled="busy"></textarea>{{ bio.length }}/160</label>
        <button class="primary" :disabled="busy || !nickname.trim()">{{ busy ? '저장 중…' : '저장' }}</button>
      </form>
      <form v-else-if="section === 'password'" class="stack" @submit.prevent="updatePassword">
        <label>현재 비밀번호<input v-model="current" type="password" autocomplete="current-password" required></label>
        <label>새 비밀번호<input v-model="password" type="password" autocomplete="new-password" minlength="8" maxlength="64" required></label>
        <label>새 비밀번호 확인<input v-model="repeat" type="password" autocomplete="new-password" required></label>
        <button class="primary" :disabled="busy">비밀번호 변경</button>
      </form>
      <template v-else-if="section === 'notifications' && alerts">
        <p>받고 싶은 알림만 켜 두세요. 운영 조치 안내는 끌 수 없어요.</p>
        <label v-for="(label, type) in ALERT_TYPES" :key="type" class="row">
          <input type="checkbox" :checked="alerts[type]" :disabled="busy" @change="toggleAlert(type)"> {{ label }}
        </label>
      </template>
      <template v-else-if="section === 'devices'">
        <p>모르는 기기가 있으면 로그아웃하고 비밀번호를 바꿔 주세요.</p>
        <div class="row session">
          <strong class="grow">웹 브라우저 · 이 기기</strong>
          <span>현재 기기</span>
        </div>
        <button class="danger" @click="emit('logout')">현재 기기 로그아웃</button>
      </template>
      <template v-else-if="section === 'withdraw'">
        <p>탈퇴하면 다시 로그인할 수 없고, 프로필과 팔로우 관계가 사라져요.</p>
        <button class="danger" :disabled="busy" @click="leave">계정 탈퇴</button>
      </template>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="notice" role="status">{{ notice }}</p>
    </div>
  </section>
</template>
<style scoped>
.settings-page { width: min(100%, 620px); margin: 20px auto; }
.settings-page h1 { margin: 0 0 16px; }
.settings-menu { display: grid; border: 1px solid var(--line); border-radius: 16px; }
.settings-menu a { display: flex; align-items: center; justify-content: space-between; min-height: 52px; padding: 8px 16px; }
.settings-menu a + a { border-top: 1px solid var(--line); }
.settings-menu a:hover { opacity: 1; background: #f5f5f5; }
.settings-menu a:first-child { border-radius: 15px 15px 0 0; }
.settings-menu a:last-child { border-radius: 0 0 15px 15px; }
.settings-menu span { color: var(--muted); font-size: 22px; line-height: 1; }
.back-link { display: inline-flex; align-items: center; gap: 8px; min-height: 44px; color: var(--blue); font-weight: 700; }
.pane { max-width: 520px; }
.profile-avatar { --size: 64px; }
.photo-action { justify-self: start; }
.session { border: 1px solid var(--line); border-radius: 12px; padding: 20px; }
.session span { color: #13714e; }
.danger { justify-self: start; font-weight: bold; }
.logout { min-height: 44px; margin-top: 12px; padding: 0 12px; }
.retry { justify-self: start; }
</style>

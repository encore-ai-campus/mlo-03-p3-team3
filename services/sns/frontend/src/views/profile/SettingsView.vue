<script setup>
import { computed, onUnmounted, ref, watch } from 'vue'
import { auth, discovery, media, otherName, people } from '../../api/user'
import { session } from '../../stores/session'
import MentionMenu from '../../components/common/MentionMenu.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'
import LoadFailed from '../../components/common/LoadFailed.vue'
import UserIcon from '../../components/common/UserIcon.vue'
import SafetyView from '../safety/SafetyView.vue'
import { findSettings, labelOf } from './settings'

const props = defineProps({ section: { type: String, default: '' } })
const emit = defineEmits(['logout', 'notify', 'password-changed'])
const SAFETY = { blocked: '차단한 계정', actions: '내 조치', reports: '신고 내역' }
const ALERT_TYPES = { comment: '댓글', mention: '언급', like: '좋아요', follow: '새 팔로워', invite: '그룹 대화 초대' }
// 넓은 화면은 목록과 내용을 나란히, 좁은 화면은 하나씩 보여 준다.
const screen = window.matchMedia('(min-width: 721px)')
const wide = ref(screen.matches)
const resize = event => { wide.value = event.matches }
screen.addEventListener('change', resize)
onUnmounted(() => screen.removeEventListener('change', resize))
const section = computed(() => labelOf(props.section) ? props.section : wide.value ? 'profile' : '')
const search = ref('')
const groups = computed(() => findSettings(search.value))
const heading = ref(null)
const listHeading = ref(null)
const nickname = ref(session.user.nickname)
const bio = ref('')
const bioField = ref(null)
const avatarUrl = ref(session.user.avatar_url || '')
const saved = ref({ nickname: '', bio: '' })
const changed = computed(() => nickname.value.trim() !== saved.value.nickname || bio.value.trim() !== saved.value.bio)
const picker = ref(null)
const photoMenu = ref(null)
const photoBusy = ref(false)
const leaveMenu = ref(null)
const current = ref('')
const password = ref('')
const repeat = ref('')
const alerts = ref(null)
const error = ref('')
const busy = ref(false)
const profileLoaded = ref(false)
const loading = ref(false)
const loadError = ref('')
const retry = ref(0)

watch(section, id => (id ? heading : listHeading).value?.focus(), { flush: 'post' })
watch([section, retry], async ([id], _, onCleanup) => {
  error.value = loadError.value = ''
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
      applyProfile(profile)
      nickname.value = saved.value.nickname
      bio.value = saved.value.bio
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

async function run(action, message = '') {
  if (busy.value) return false
  error.value = ''
  busy.value = true
  const currentSection = section.value
  try {
    await action()
    if (message) emit('notify', message)
    return true
  } catch (err) {
    if (section.value === currentSection) error.value = err.message
    return false
  } finally {
    busy.value = false
  }
}
// 사진이 있으면 메뉴를, 없으면 파일 고르기 창을 바로 연다.
function changePhoto() {
  if (avatarUrl.value) photoMenu.value.showModal()
  else picker.value.click()
}
function pickPhoto() {
  photoMenu.value.close()
  picker.value.click()
}
function applyProfile(profile) {
  avatarUrl.value = profile.avatar_url || ''
  saved.value = { nickname: profile.nickname, bio: profile.bio ?? '' }
  if (session.user?.handle === profile.handle) {
    session.user.nickname = profile.nickname
    session.user.avatar_url = profile.avatar_url
  }
}
// 사진은 고르거나 삭제하는 즉시 반영한다. 입력 중이던 이름·소개는 보내지도 바꾸지도 않는다.
async function setPhoto(action, message) {
  photoBusy.value = true
  await run(action, message)
  photoBusy.value = false
}
function selectPhoto(event) {
  const file = event.target.files?.[0]
  if (!file) return
  event.target.value = ''
  if (file.size > 5 * 1024 * 1024) {
    error.value = '프로필 사진은 5MB 이하로 선택해 주세요.'
    return
  }
  setPhoto(async () => {
    const { id } = await media.upload(file, 'profile')
    try {
      applyProfile(await people.updateProfile({ avatar_media_id: id }))
    } catch (err) {
      // 프로필에 붙지 못한 사진은 서버에 남기지 않는다. 이미 붙었으면 서버가 삭제를 거절한다.
      void media.remove(id).catch(() => {})
      throw err
    }
  }, '프로필 사진을 바꿨어요')
}
function removePhoto() {
  photoMenu.value.close()
  setPhoto(async () => applyProfile(await people.updateProfile({ avatar_media_id: null })), '프로필 사진을 삭제했어요')
}

function save() {
  run(async () => {
    applyProfile(await people.updateProfile({ nickname: nickname.value.trim(), bio: bio.value.trim() }))
    nickname.value = saved.value.nickname
    bio.value = saved.value.bio
  }, '프로필을 저장했어요')
}
async function updatePassword() {
  if (password.value !== repeat.value) {
    error.value = '새 비밀번호가 일치하지 않아요.'
    return
  }
  if (await run(() => auth.changePassword(current.value, password.value))) emit('password-changed')
}
function toggleAlert(type) {
  const enabled = !alerts.value[type]
  run(async () => { alerts.value = await discovery.saveNotificationSettings({ [type]: enabled }) }, '알림 설정을 저장했어요')
}
async function leave() {
  leaveMenu.value.close()
  if (await run(() => auth.withdraw())) {
    session.user = null
    location.hash = '/login'
  }
}
</script>
<template>
  <div class="settings-page">
    <section v-if="wide || !section" class="list">
      <h1 ref="listHeading" tabindex="-1">설정</h1>
      <label class="bare-field find"><UserIcon name="search" /><input v-model="search" type="search" placeholder="검색" aria-label="설정 검색"></label>
      <nav aria-label="설정 항목">
        <template v-for="[title, items] in groups" :key="title">
          <h2>{{ title }}</h2>
          <template v-for="item in items" :key="item.id">
            <button v-if="item.id === 'logout'" class="item" type="button" @click="emit('logout')"><UserIcon :name="item.icon" />{{ item.label }}</button>
            <a v-else class="item" :href="'#/settings/' + item.id" :aria-current="section === item.id ? 'page' : null"><UserIcon :name="item.icon" />{{ item.label }}</a>
          </template>
        </template>
      </nav>
      <p v-if="!groups.length" class="none" role="status">찾는 설정이 없어요.</p>
    </section>
    <section v-if="section" class="pane" :class="{ broad: section === 'actions' }">
      <a v-if="!wide" class="back-link" href="#/settings"><UserIcon name="back" />설정</a>
      <h1 ref="heading" tabindex="-1">{{ labelOf(section) }}</h1>
      <SafetyView v-if="SAFETY[section]" :key="section" :only="SAFETY[section]" />
      <div v-else class="stack">
        <div v-if="loading" class="stack loading" role="status" aria-label="설정을 불러오는 중">
          <template v-if="section === 'profile'"><span class="skeleton photo-wait"></span><span class="skeleton hint-wait"></span><span class="skeleton field-wait"></span><span class="skeleton bio-wait"></span></template>
          <template v-else>
            <span class="skeleton guide-wait"></span>
            <div class="card"><div v-for="(_, type) in ALERT_TYPES" :key="type" class="row"><span class="grow"><i class="skeleton label-wait"></i></span><span class="skeleton switch-wait"></span></div></div>
          </template>
        </div>
        <LoadFailed v-else-if="loadError" what="설정을" :detail="loadError" @retry="retry++" />
        <form v-else-if="section === 'profile'" class="stack" @submit.prevent="save">
          <div class="row photo-card">
            <button class="photo" type="button" aria-label="프로필 사진 변경" :disabled="busy" @click="changePhoto">
              <UserAvatar :handle="session.user.handle" :name="saved.nickname" :src="avatarUrl" />
            </button>
            <span class="grow who"><b>{{ session.user.handle }}</b><small v-if="otherName({ handle: session.user.handle, nickname: saved.nickname })">{{ saved.nickname }}</small></span>
            <button class="primary" type="button" aria-describedby="profile-photo-hint" :disabled="busy" @click="changePhoto">{{ photoBusy ? '바꾸는 중…' : '사진 변경' }}</button>
            <input ref="picker" type="file" accept="image/jpeg,image/png,image/webp" aria-label="프로필 사진 파일" hidden @change="selectPhoto">
          </div>
          <small id="profile-photo-hint" class="photo-hint">JPG, PNG, WebP 사진을 5MB까지 올릴 수 있어요.</small>
          <label class="field"><small>이름</small><input v-model="nickname" maxlength="30" required :disabled="busy"></label>
          <label class="field"><small>소개<span aria-hidden="true">{{ bio.length }} / 160</span></small><textarea ref="bioField" v-model="bio" maxlength="160" rows="4" :disabled="busy"></textarea></label>
          <MentionMenu v-model="bio" :field="bioField" />
          <button class="primary submit" :disabled="busy || !nickname.trim() || !changed">{{ busy && !photoBusy ? '저장 중…' : '저장' }}</button>
          <dialog ref="photoMenu" class="photo-menu" aria-labelledby="photo-menu-title" @click.self="photoMenu.close()">
            <h2 id="photo-menu-title">프로필 사진 바꾸기</h2>
            <button class="blue" type="button" @click="pickPhoto">사진 업로드</button>
            <button class="danger" type="button" @click="removePhoto">현재 사진 삭제</button>
            <button type="button" @click="photoMenu.close()">취소</button>
          </dialog>
        </form>
        <form v-else-if="section === 'password'" class="stack" @submit.prevent="updatePassword">
          <p class="muted">바꾸면 모든 기기에서 로그아웃돼요. 새 비밀번호로 다시 로그인해 주세요.</p>
          <label class="field"><small>현재 비밀번호</small><input v-model="current" type="password" autocomplete="current-password" required></label>
          <label class="field"><small>새 비밀번호</small><input v-model="password" type="password" autocomplete="new-password" minlength="8" maxlength="64" required></label>
          <label class="field"><small>새 비밀번호 확인</small><input v-model="repeat" type="password" autocomplete="new-password" required></label>
          <button class="primary submit" :disabled="busy">{{ busy ? '바꾸는 중…' : '비밀번호 변경' }}</button>
        </form>
        <template v-else-if="section === 'notifications' && alerts">
          <p>받고 싶은 알림만 켜 두세요. 운영 조치 안내는 끌 수 없어요.</p>
          <div class="card">
            <label v-for="(label, type) in ALERT_TYPES" :key="type" class="row">
              <span class="grow">{{ label }}</span>
              <input class="switch" type="checkbox" role="switch" :checked="alerts[type]" :disabled="busy" @change="toggleAlert(type)">
            </label>
          </div>
        </template>
        <template v-else-if="section === 'devices'">
          <p>모르는 기기가 있으면 로그아웃하고 비밀번호를 바꿔 주세요.</p>
          <div class="row session">
            <UserIcon name="device" />
            <strong class="grow">웹 브라우저 · 이 기기<small>현재 기기</small></strong>
            <button class="signout" @click="emit('logout')">로그아웃</button>
          </div>
        </template>
        <template v-else-if="section === 'withdraw'">
          <div class="row photo-card">
            <span class="photo"><UserAvatar :handle="session.user.handle" :name="session.user.nickname" :src="session.user.avatar_url || ''" /></span>
            <span class="grow who"><b>{{ session.user.handle }}</b><small>이 계정을 탈퇴해요</small></span>
          </div>
          <h2 class="ask">탈퇴하면 이렇게 돼요</h2>
          <ul class="effects">
            <li><UserIcon name="logout" /><p><b>다시 로그인할 수 없어요</b>탈퇴하면 모든 기기에서 바로 로그아웃돼요.</p></li>
            <li><UserIcon name="user" /><p><b>프로필과 팔로우 관계가 사라져요</b>팔로워와 팔로잉이 모두 끊기고 되돌릴 수 없어요.</p></li>
            <li><UserIcon name="photo" /><p><b>올린 게시물은 남아 있어요</b>남기고 싶지 않은 게시물은 먼저 삭제해 주세요. <a class="blue" href="#/profile">내 게시물 보기</a></p></li>
          </ul>
          <div class="ending">
            <p>탈퇴는 되돌릴 수 없으니 한 번 더 확인해 주세요.</p>
            <button class="leave" type="button" :disabled="busy" @click="leaveMenu.showModal()">{{ busy ? '탈퇴하는 중…' : '계정 탈퇴' }}</button>
          </div>
          <dialog ref="leaveMenu" class="photo-menu" aria-labelledby="leave-title" aria-describedby="leave-text" @click.self="leaveMenu.close()">
            <h2 id="leave-title">계정을 탈퇴할까요?</h2>
            <p id="leave-text">{{ session.user.handle }} 계정은 되돌릴 수 없어요.</p>
            <button class="danger" type="button" @click="leave">탈퇴</button>
            <button type="button" autofocus @click="leaveMenu.close()">취소</button>
          </dialog>
        </template>
        <p v-if="error" role="alert">{{ error }}</p>
      </div>
    </section>
  </div>
</template>
<style scoped>
.settings-page { display: grid; grid-template-columns: clamp(260px, 30vw, 360px) minmax(0, 1fr); min-height: 100dvh; }
h1:focus { outline: none; }
.list { position: sticky; top: 0; height: 100dvh; overflow-y: auto; padding: 32px 16px 24px; border-right: 1px solid var(--line); }
.list h1 { padding: 0 12px; font-size: 20px; }
.find { min-height: 44px; margin: 20px 0 8px; padding: 0 16px; border-radius: 22px; background: #f3f5f7; cursor: text; }
.find svg { width: 18px; height: 18px; flex: none; }
.find:focus-within { box-shadow: inset 0 0 0 1px #a8a8a8; }
.list h2 { padding: 20px 12px 6px; color: var(--muted); font-size: 12px; }
.item { display: flex; align-items: center; gap: 14px; width: 100%; min-height: 48px; padding: 8px 12px; border-radius: 8px; text-align: left; font-size: 14px; }
.item svg { flex: none; stroke-width: 1.8; }
.item:hover { opacity: 1; background: #f7f7f7; }
.item[aria-current] { background: #f0f0f0; font-weight: 700; }
.none { padding: 32px 12px; color: var(--muted); text-align: center; }
.pane { width: min(100%, 668px); margin: 0 auto; padding: 32px 24px 64px; }
.pane h1 { margin-bottom: 24px; font-size: 20px; }
.back-link { display: inline-flex; align-items: center; gap: 8px; min-height: 44px; font-weight: 700; }
.back-link svg { width: 20px; height: 20px; }
.card { border: 1px solid var(--line); border-radius: 16px; }
.card .row { min-height: 60px; padding: 8px 20px; font-size: 15px; cursor: pointer; }
.card .row + .row { border-top: 1px solid #efefef; }
.photo-card { padding: 16px; border-radius: 20px; background: #f3f5f7; }
.photo-wait { height: 88px; border-radius: 20px; }
.hint-wait { width: 50%; height: 19px; margin-top: -8px; }
.guide-wait { width: 60%; height: 21px; }
.field-wait { height: 66px; border-radius: 12px; }
.bio-wait { height: 138px; border-radius: 12px; }
.label-wait { width: 45%; height: 14px; }
.switch-wait { flex: none; width: 44px; height: 26px; border-radius: 13px; }
.photo-card .photo { display: flex; --size: 56px; font-size: 20px; border-radius: 50%; }
.photo-card .primary { flex: none; min-height: 36px; }
.who { display: grid; line-height: 1.35; }
.who b { font-size: 16px; }
.who small { font-size: 14px; }
.photo-hint { margin: -8px 4px 0; }
/* 이름표와 글자 수를 입력칸 테두리 안에 함께 둔다. */
.field { display: block; padding: 10px 16px; border: 1px solid var(--line); border-radius: 12px; cursor: text; }
.field:focus-within { border-color: #737373; }
.field small { display: flex; justify-content: space-between; }
.field :is(input, textarea) { display: block; padding: 2px 0; border: 0; border-radius: 0; background: transparent; font-size: 16px; }
.field textarea { resize: none; }
.submit { min-height: 44px; }
.photo-menu { width: min(400px, calc(100% - 28px)); padding: 0; border: 0; border-radius: 20px; text-align: center; color: inherit; }
.photo-menu::backdrop { background: #0009; }
.photo-menu[open] { animation: menu-in .2s var(--ease-out); }
.photo-menu[open]::backdrop { animation: backdrop-in .15s ease-out; }
@keyframes menu-in { from { opacity: 0; transform: scale(.96); } }
@keyframes backdrop-in { from { opacity: 0; } }
@media (prefers-reduced-motion: reduce) { .photo-menu[open] { animation: backdrop-in .15s ease-out; } }
.photo-menu h2 { padding: 28px 16px 24px; }
.photo-menu button { display: block; width: 100%; min-height: 48px; border-top: 1px solid var(--line); }
.photo-menu button:focus-visible { outline-offset: -4px; }
.photo-menu .danger { font-weight: 700; }
.photo-menu h2:has(+ p) { padding-bottom: 4px; }
.photo-menu p { padding: 0 24px 24px; color: var(--muted); }
.pane.broad { width: min(100%, 848px); }
.ask { margin-top: 16px; font-size: 16px; }
.effects { display: grid; margin: 0; padding: 4px 20px; border: 1px solid var(--line); border-radius: 16px; list-style: none; }
.effects li { display: grid; grid-template-columns: 40px 1fr; gap: 14px; align-items: center; padding: 16px 0; }
.effects li + li { border-top: 1px solid #efefef; }
.effects svg { box-sizing: content-box; width: 20px; height: 20px; padding: 10px; border-radius: 50%; background: #f3f5f7; stroke-width: 1.8; }
.effects p { color: #555; word-break: keep-all; text-wrap: pretty; }
.effects b { display: block; color: #000; font-size: 15px; }
.ending { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px 24px; margin-top: 16px; padding-top: 20px; border-top: 1px solid var(--line); }
.ending p { color: var(--muted); }
.leave { min-height: 40px; padding: 0 20px; border-radius: 20px; background: #d9263a; color: white; font-weight: 700; }
.session { gap: 14px; border: 1px solid var(--line); border-radius: 16px; padding: 16px 20px; }
.session svg { box-sizing: content-box; flex: none; width: 20px; height: 20px; padding: 10px; border-radius: 50%; background: #f3f5f7; }
.session strong { display: grid; font-size: 15px; line-height: 1.4; }
.session small { color: #13714e; font-weight: 400; }
.signout { flex: none; min-height: 36px; padding: 0 16px; border: 1px solid var(--line); border-radius: 18px; color: var(--error); font-weight: 700; }
.signout:hover { opacity: 1; background: #fff5f5; }
.danger { justify-self: start; font-weight: bold; }
@media (max-width: 720px) {
  .settings-page { display: block; min-height: 0; padding-bottom: 80px; }
  .list { position: static; height: auto; padding: 20px 8px; border-right: 0; }
  .pane { padding: 8px 16px 24px; }
  .leave { width: 100%; min-height: 44px; }
  .pane h1 { margin: 8px 0 20px; }
}
</style>

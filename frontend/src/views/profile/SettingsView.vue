<script setup>
import { ref } from 'vue'
import { me, changePassword, state } from '../../stores/demo'
import UserAvatar from '../../components/common/UserAvatar.vue'

const emit = defineEmits(['logout'])
const tab = ref('프로필 편집')
const nickname = ref(me.value.nickname)
const bio = ref(me.value.bio)
const photo = ref(me.value.avatar_url)
const current = ref('')
const password = ref('')
const repeat = ref('')
const notice = ref('')
const error = ref('')

async function selectPhoto(event) {
  const file = event.target.files[0]
  if (!file) return
  if (file.size > 5242880 || !['image/jpeg','image/png','image/webp'].includes(file.type)) {
    error.value = '5MB 이하의 JPEG, PNG, WebP 사진을 선택하세요.'
    return
  }
  try {
    const image = await createImageBitmap(file)
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = 200
    const size = Math.min(image.width, image.height)
    canvas.getContext('2d').drawImage(image, (image.width - size) / 2, (image.height - size) / 2, size, size, 0, 0, 200, 200)
    image.close()
    photo.value = canvas.toDataURL('image/webp')
    error.value = ''
  } catch {
    error.value = '사진을 읽을 수 없어요.'
  }
}
function save() {
  Object.assign(me.value, { nickname: nickname.value.trim(), bio: bio.value.trim(), avatar_url: photo.value })
  notice.value = '프로필을 저장했어요.'
}
async function updatePassword() {
  notice.value = ''
  error.value = ''
  if (password.value !== repeat.value) {
    error.value = '새 비밀번호가 일치하지 않아요.'
    return
  }
  try {
    await changePassword(current.value, password.value)
    current.value = password.value = repeat.value = ''
    notice.value = '비밀번호를 변경했어요.'
  } catch (err) {
    error.value = err.message
  }
}
function leave() {
  if (!window.confirm('현재 탭에서 계정과 작성한 내용을 삭제할까요?')) return
  const handle = state.current
  state.messages = state.messages.filter(item => ![item.sender, item.recipient].includes(handle))
  state.posts = state.posts.filter(item => item.author !== handle)
  for (const post of state.posts) {
    post.comments = post.comments.filter(item => item.author !== handle)
    post.likes = post.likes.filter(name => name !== handle)
  }
  state.reports = state.reports.filter(item => item.by !== handle)
  state.events = state.events.filter(item => ![item.target, item.actor].includes(handle))
  state.users = state.users.filter(user => user.handle !== handle)
  for (const user of state.users) {
    user.following = user.following.filter(item => item !== handle)
    user.blocked = user.blocked.filter(item => item !== handle)
  }
  emit('logout')
}
</script>
<template>
  <section class="settings-page">
    <div class="settings-grid">
      <div class="choices">
        <h1>설정</h1>
        <button v-for="label in ['프로필 편집','비밀번호 변경','로그인한 기기','개인정보와 데이터','계정 탈퇴']" :key="label" :aria-pressed="tab === label" @click="tab = label; error = notice = ''">{{ label }}</button>
        <a href="#/safety">안전 센터</a>
        <button @click="$emit('logout')">로그아웃</button>
      </div>
      <div class="stack pane">
        <h2>{{ tab }}</h2>
        <form v-if="tab === '프로필 편집'" class="stack" @submit.prevent="save">
          <div class="row">
            <img v-if="photo" :src="photo" width="44" height="44" alt="프로필 미리보기">
            <UserAvatar v-else :handle="me.handle" />
            <b class="grow">{{ me.handle }}</b>
            <input ref="photoInput" hidden type="file" accept="image/png,image/jpeg,image/webp" @change="selectPhoto">
            <button class="blue" type="button" @click="$refs.photoInput.click()">사진 변경</button>
          </div>
          <label>이름<input v-model="nickname" maxlength="30" required></label>
          <label>소개<textarea v-model="bio" maxlength="160" rows="4"></textarea>{{ bio.length }}/160</label>
          <small>이메일은 다른 사람에게 보이지 않아요.</small>
          <button class="primary" :disabled="!nickname.trim()">저장</button>
        </form>
        <template v-if="tab === '비밀번호 변경'">
          <form v-if="me.digest" class="stack" @submit.prevent="updatePassword">
            <label>현재 비밀번호<input v-model="current" type="password" autocomplete="current-password" required></label>
            <label>새 비밀번호<input v-model="password" type="password" autocomplete="new-password" minlength="8" maxlength="64" required></label>
            <label>새 비밀번호 확인<input v-model="repeat" type="password" autocomplete="new-password" required></label>
            <button class="primary">비밀번호 변경</button>
          </form>
          <p v-else>가입한 계정에서 비밀번호를 변경할 수 있어요.</p>
        </template>
        <template v-if="tab === '로그인한 기기'">
          <p>모르는 기기가 있으면 로그아웃하고 비밀번호를 바꿔 주세요.</p>
          <div class="row session">
            <strong class="grow">웹 브라우저 · 이 탭</strong>
            <span>현재 기기</span>
          </div>
          <button class="danger" @click="$emit('logout')">현재 기기 로그아웃</button>
        </template>
        <template v-if="tab === '개인정보와 데이터'">
          <p>게시물 공개 범위 · 전체 공개</p>
          <p>사용자 이름, 이름, 소개와 사진이 다른 사용자에게 표시돼요.</p>
          <label><input v-model="me.notifications" type="checkbox"> 알림 받기</label>
          <label><input v-model="me.personalized_ads" type="checkbox"> 맞춤 광고 허용</label>
        </template>
        <template v-if="tab === '계정 탈퇴'">
          <button v-if="me.digest" class="danger" @click="leave">이 탭에서 계정 탈퇴</button>
          <p v-else>미리보기 계정입니다.</p>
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

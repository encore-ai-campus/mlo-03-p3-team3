<script setup>
import { nextTick, ref } from 'vue'
import { login } from '../api'
import { snsUrl } from '../campaign'
import cafe from '../assets/cafe.svg'

defineProps({ notice: { type: String, default: '' } })
const emit = defineEmits(['entered'])
const email = ref('')
const password = ref('')
const show = ref(false)
const busy = ref(false)
const error = ref('')
const alert = ref(null)

async function submit() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await login(email.value, password.value)
    password.value = ''
    emit('entered')
  } catch (err) {
    error.value = err.message
    await nextTick()
    alert.value?.focus()
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <div class="login">
    <section class="entry">
      <div class="logo">tmi<i>.</i> <span>광고</span></div>
      <form @submit.prevent="submit">
        <h1>내 게시물을 더 많은 사람의 피드로</h1>
        <p class="sub">tmi에서 쓰던 계정으로 로그인하세요.</p>
        <p v-if="notice && !error" class="notice changed" role="status">{{ notice }}</p>
        <div v-if="error" ref="alert" class="alert" role="alert" tabindex="-1">{{ error }}</div>
        <label for="email">이메일</label>
        <input id="email" v-model.trim="email" type="email" autocomplete="username" maxlength="255" required>
        <label for="password">비밀번호</label>
        <div class="password">
          <input id="password" v-model="password" :type="show ? 'text' : 'password'" autocomplete="current-password" maxlength="64" required>
          <button type="button" :aria-pressed="show" aria-label="비밀번호 표시" @click="show = !show">{{ show ? '숨기기' : '보기' }}</button>
        </div>
        <button class="btn pri" :disabled="busy">{{ busy ? '로그인 중…' : '로그인' }}</button>
        <p class="sub note">관리자가 광고주로 등록한 계정만 들어올 수 있어요. 등록이 필요하면 운영팀에 문의하세요.</p>
      </form>
      <a class="back" :href="snsUrl()">tmi로 돌아가기</a>
    </section>
    <!-- 회색 글 사이에서 광고 한 장만 또렷하게 보이는 피드. 실제 사람이나 숫자는 넣지 않는다. -->
    <div class="feed" aria-hidden="true">
      <div class="post"><div class="who"><i></i><b></b></div><div class="pic"></div></div>
      <div class="post ad">
        <div class="who"><i></i><div><b></b><span>광고</span></div></div>
        <img :src="cafe" alt="">
        <div class="cta">게시물 보기 <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M9 5l7 7-7 7" /></svg></div>
      </div>
      <div class="post"><div class="who"><i></i><b></b></div><div class="pic"></div></div>
    </div>
  </div>
</template>
<style scoped>
.login { min-height: 100dvh; display: grid; grid-template-columns: minmax(420px, 5fr) 6fr; }
.entry { display: flex; flex-direction: column; padding: 40px clamp(24px, 6vw, 96px); }
.logo span { font-size: 18px; letter-spacing: -.5px; }
form { margin: auto 0; width: min(380px, 100%); display: flex; flex-direction: column; padding: 48px 0; }
h1 { font-size: 32px; line-height: 1.3; letter-spacing: -1.2px; text-wrap: balance; }
h1 + .sub { margin: 10px 0 24px; font-size: 15px; }
label { margin: 14px 0 6px; font-weight: 700; font-size: 13px; }
input { width: 100%; height: 48px; padding: 0 14px; border: 1px solid var(--line); border-radius: 8px; background: white; font-size: 16px; }
input:focus-visible { outline: none; border-color: var(--blue); box-shadow: 0 0 0 1px var(--blue); }
.notice.changed { margin-top: 0; }
.password { position: relative; }
.password input { padding-right: 72px; }
.password button { position: absolute; inset: 0 0 0 auto; padding: 0 14px; font-weight: 700; font-size: 13px; }
.btn { margin-top: 22px; min-height: 48px; font-size: 15px; }
.note { margin-top: 16px; font-size: 13px; }
.back { width: fit-content; color: var(--blue-dark); font-weight: 700; }
.back:hover { text-decoration: underline; }
.feed { background: #eaf1ff; display: flex; flex-direction: column; justify-content: center; align-items: center; gap: 24px; height: 100dvh; position: sticky; top: 0; overflow: hidden; }
.post { width: 300px; flex: none; border-radius: 12px; background: white; opacity: .55; }
.who { display: flex; align-items: center; gap: 10px; padding: 12px 14px; }
.who i { width: 34px; height: 34px; border-radius: 50%; background: #d5dded; }
.who b { display: block; width: 84px; height: 10px; border-radius: 5px; background: #d5dded; }
.pic { height: 230px; background: #dde4f1; border-radius: 0 0 12px 12px; }
.ad { width: 380px; opacity: 1; overflow: hidden; box-shadow: 0 18px 50px rgb(8 60 160 / .18); animation: arrive .7s cubic-bezier(.23, 1, .32, 1) both; }
.ad .who span { font-size: 12px; line-height: 1.6; color: var(--muted); }
.ad img { display: block; width: 100%; aspect-ratio: 1.12; object-fit: cover; }
.cta { display: flex; justify-content: space-between; align-items: center; padding: 14px; background: var(--blue-dark); color: white; font-weight: 700; }
@keyframes arrive { from { opacity: 0; transform: scale(.94); } }
@media (prefers-reduced-motion: reduce) { .ad { animation: none; } }
@media (max-width: 860px) {
  .login { grid-template-columns: 1fr; }
  .feed { display: none; }
  .entry { min-height: 100dvh; padding: 24px; }
  h1 { font-size: 27px; }
}
</style>

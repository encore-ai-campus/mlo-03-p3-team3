<script setup>
import { computed, onMounted, onUnmounted, ref, watchEffect } from 'vue'
import { campaigns, logout, profile } from './api'
import AdsView from './views/AdsView.vue'
import BillingView from './views/BillingView.vue'
import DashboardView from './views/DashboardView.vue'
import DetailView from './views/DetailView.vue'
import LoginView from './views/LoginView.vue'
import NewAdView from './views/NewAdView.vue'
import ProfileView from './views/ProfileView.vue'
import ReportView from './views/ReportView.vue'

const MENU = {
  dashboard: ['대시보드', 'M4 5h7v6H4zM13 5h7v3h-7zM13 11h7v8h-7zM4 14h7v5H4z'],
  ads: ['광고', 'M4 10v4l11 5V5z M15 9a4 4 0 0 1 0 6 M7 15l1 5h3l-1-3.7'],
  reports: ['성과', 'M4 4v16h16M8 16v-4M12 16V8M16 16v-6'],
  billing: ['광고비', 'M3 7h18v12H3zM3 11h18M7 15h4'],
}
const account = ref(null)
const needsLogin = ref(false)
const toast = ref(null)
let toastTimer
const error = ref(null)
const reason = ref('')
const route = ref(location.hash)
const page = computed(() => {
  const name = route.value.split('/')[1]
  return MENU[name] || name === 'profile' ? name : 'dashboard'
})
const state = computed(() => route.value.split('/')[2] || '')
// 성과에서 바로 여는 수정 창. budget 또는 creative/<소재 번호>
const wish = computed(() => route.value.split('/').slice(3))

async function load() {
  error.value = null
  try {
    account.value = await campaigns()
    needsLogin.value = false
    notify('')
  } catch (err) {
    if (err.status === 401) expire()
    else {
      // 광고주가 아닌 계정이면 로그인 화면 대신 이유를 보여 준다.
      needsLogin.value = false
      reason.value = err.code === 'ADVERTISER_SUSPENDED' ? await profile().then(row => row.suspend_reason, () => '') : ''
      error.value = err
    }
  }
}
function expire() {
  account.value = null
  error.value = null
  needsLogin.value = true
}
function passwordChanged() {
  expire()
  notify('비밀번호를 바꿨어요', '새 비밀번호로 로그인해 주세요.')
}
function notify(title, text = '') {
  clearTimeout(toastTimer)
  toast.value = title ? { title, text } : null
  toastTimer = setTimeout(() => { toast.value = null }, text ? 6000 : 3500)
}
async function signOut() {
  try {
    await logout()
    expire()
  } catch (err) {
    error.value = err
  }
}
function replace(changed) {
  account.value.items = account.value.items.map(item => item.id === changed.id ? changed : item)
}
function navigate() {
  route.value = location.hash
  window.scrollTo(0, 0)
}
onMounted(() => {
  window.addEventListener('hashchange', navigate)
  load()
})
onUnmounted(() => {
  window.removeEventListener('hashchange', navigate)
  clearTimeout(toastTimer)
})
watchEffect(() => {
  document.title = (needsLogin.value ? '로그인' : MENU[page.value]?.[0] ?? '내 정보') + ' · tmi 광고'
})
</script>

<template>
  <div class="toast" role="status">
    <div v-if="toast"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg><p><b>{{ toast.title }}</b>{{ toast.text }}</p></div>
  </div>
  <LoginView v-if="needsLogin" @entered="load" />
  <section v-else-if="error" class="stop">
    <div class="logo">tmi<i>.</i></div>
    <template v-if="error.status === 403">
      <h1>{{ error.code === 'ADVERTISER_SUSPENDED' ? '정지된 광고주 계정이에요' : '광고를 쓸 수 없는 계정이에요' }}</h1>
      <p v-if="reason" class="why"><strong>정지된 이유</strong> {{ reason }}</p>
      <p v-if="error.code === 'ADVERTISER_SUSPENDED'" class="sub">모든 광고가 멈췄어요. 다시 쓰려면 운영팀에 문의하세요.</p>
      <p v-else class="sub">관리자가 광고주로 등록하면 바로 쓸 수 있어요. 운영팀에 등록을 요청하거나 다른 계정으로 로그인하세요.</p>
    </template>
    <template v-else>
      <h1>광고 정보를 불러오지 못했어요</h1>
      <p class="sub" role="alert">{{ error.message }}</p>
    </template>
    <div><button class="btn" @click="load">다시 시도</button><button class="btn pri" @click="signOut">다른 계정으로 로그인</button></div>
  </section>
  <p v-else-if="!account" class="stop sub" role="status">불러오는 중…</p>
  <div v-else class="shell">
    <aside>
      <a class="logo" href="#/dashboard" aria-label="tmi 광고 대시보드">tmi<i>.</i> <span>광고</span></a>
      <nav aria-label="광고 메뉴">
        <a v-for="([label, path], id) in MENU" :key="id" :href="'#/' + id" :aria-current="page === id ? 'page' : null">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="path" /></svg>{{ label }}
        </a>
      </nav>
      <a class="btn pri" href="#/ads/new">새 광고 만들기</a>
      <div class="account"><a href="#/profile" :aria-current="page === 'profile' ? 'page' : null"><strong>{{ account.advertiser }}</strong><span>내 정보</span></a><button @click="signOut">로그아웃</button></div>
    </aside>
    <div class="content">
      <DashboardView v-if="page === 'dashboard'" :items="account.items" @expired="expire" />
      <ReportView v-else-if="page === 'reports'" @expired="expire" />
      <BillingView v-else-if="page === 'billing'" @expired="expire" />
      <ProfileView v-else-if="page === 'profile'" @changed="account.advertiser = $event" @notify="notify" @password-changed="passwordChanged" @expired="expire" />
      <NewAdView v-else-if="state === 'new'" @created="load" @expired="expire" />
      <DetailView v-else-if="/^\d+$/.test(state)" :id="state" :key="state" :wish="wish" @changed="replace" @notify="notify" @expired="expire" />
      <AdsView v-else :items="account.items" :state="state" @changed="replace" @notify="notify" @expired="expire" />
    </div>
  </div>
</template>

<style scoped>
/* 화면 위에 잠깐 떴다 사라지는 알림 */
.toast { position: fixed; z-index: 6; inset: calc(20px + env(safe-area-inset-top)) 16px auto; display: flex; justify-content: center; pointer-events: none; }
.toast > div { max-width: 440px; display: flex; align-items: center; gap: 12px; padding: 14px 20px 14px 16px; border-radius: 14px; background: #202623; color: white; box-shadow: 0 8px 28px rgb(0 0 0 / .22); word-break: keep-all; animation: drop .25s cubic-bezier(.23, 1, .32, 1); }
.toast svg { flex: none; color: #9ce1be; }
.toast p { min-width: 0; overflow-wrap: anywhere; font-size: 13px; line-height: 1.5; }
.toast b { display: block; font-size: 15px; }
@keyframes drop { from { opacity: 0; transform: translateY(-16px); } }
@media (prefers-reduced-motion: reduce) { .toast > div { animation: none; } }
.stop { max-width: 440px; margin: 18dvh auto 0; padding: 0 24px; display: grid; gap: 12px; }
.stop .logo { margin-bottom: 12px; }
.stop div:last-child { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; }
.shell { display: grid; grid-template-columns: 240px minmax(0, 1fr); min-height: 100dvh; }
aside { position: sticky; top: 0; height: 100dvh; padding: 32px 12px 20px; display: flex; flex-direction: column; gap: 24px; border-right: 1px solid var(--line); }
aside .logo { padding: 0 12px; }
.logo span { font-size: 18px; letter-spacing: -.5px; }
nav { display: grid; gap: 4px; }
nav a { display: flex; align-items: center; gap: 12px; min-height: 44px; padding: 0 12px; border-radius: 8px; font-size: 15px; }
nav a:hover { background: #f5f5f5; }
nav [aria-current] { background: var(--soft); font-weight: 700; }
.account { margin-top: auto; padding: 14px 12px 0; border-top: 1px solid var(--line); display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.account a { min-width: 0; }
.account a:hover strong { text-decoration: underline; }
.account a span { display: block; color: var(--muted); font-size: 13px; }
.account button { min-height: 32px; flex: none; color: var(--muted); font-size: 13px; }
.account button:hover { color: black; }
.content { padding: 36px 48px 64px; }
.content > * { max-width: 1010px; margin-inline: auto; }
@media (max-width: 860px) {
  .shell { display: block; }
  aside { position: static; height: auto; padding: 14px 16px 0; border-right: 0; border-bottom: 1px solid var(--line); display: grid; grid-template-columns: 1fr auto; align-items: center; gap: 10px; }
  aside .logo { padding: 0; }
  nav { grid-column: 1 / -1; grid-row: 2; grid-template-columns: repeat(4, 1fr); }
  nav svg { display: none; }
  .account a { display: flex; gap: 8px; }
  nav a { justify-content: center; border-radius: 0; border-bottom: 2px solid transparent; }
  nav [aria-current] { background: none; border-color: black; }
  aside > .btn { grid-row: 1; grid-column: 2; }
  .account { grid-column: 1 / -1; grid-row: 3; margin: 0; padding: 4px 0; border-top: 0; font-size: 13px; }
  .content { padding: 24px 16px 48px; }
}
</style>

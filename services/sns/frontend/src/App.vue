<script setup>
import { computed, onUnmounted, ref, watchEffect } from 'vue'
import { beginPageLoad, clearPageLoad, pageStatus } from './stores/pageLoad'
import AuthView from './views/auth/AuthView.vue'
import MessagesView from './views/chat/MessagesView.vue'
import NotificationsPanel from './views/notifications/NotificationsPanel.vue'
import ProfileView from './views/profile/ProfileView.vue'
import FeedView from './views/feed/FeedView.vue'
import ComposeView from './views/posts/ComposeView.vue'
import SettingsView from './views/profile/SettingsView.vue'
import UserIcon from './components/common/UserIcon.vue'
import UserAvatar from './components/common/UserAvatar.vue'
import { session, loadSession, refreshCounts, signOut } from './stores/session'
import { trackRoute } from './stores/postOrigin'
import { leavePlace } from './composables/place'
import './assets/user.css'

// 메뉴 순서는 handoff Sidebar를 따른다: 홈 · 검색 · 메시지 · 알림 · 만들기 · 프로필, 맨 아래 설정. 조치와 신고 내역은 설정에 있다.
const nav = { home: '홈', search: '검색', messages: '메시지', alerts: '알림', create: '만들기', profile: '프로필', settings: '설정' }
openSettingsForSafety()
const route = ref(location.hash)
const toast = ref(null)
const postDeleted = ref(0)
let postNoticeTimer
let toastTimer
const page = computed(() => route.value.split('/')[1] || 'home')
const param = computed(() => {
  try { return decodeURIComponent(route.value.split('/')[2] || '') }
  catch { return '' }
})
// 검색은 화면 맨 위 검색창(탐색 화면)으로 하고, 알림만 왼쪽 패널로 연다.
const alerting = computed(() => page.value === 'alerts')
// 알림 메뉴를 다시 누르면 패널을 닫는다.
const menuLink = id => id === 'alerts' && alerting.value ? '#/home' : '#/' + id

// 안전 센터는 설정으로 합쳤다. 저장해 둔 예전 주소는 설정의 내 조치로 보낸다.
function openSettingsForSafety() {
  if (location.hash.split('/')[1] === 'safety') history.replaceState(null, '', '#/settings/actions')
}
function navigate() {
  openSettingsForSafety()
  trackRoute(route.value, location.hash)
  route.value = location.hash
  beginPageLoad()
  leavePlace()
}
window.addEventListener('hashchange', navigate)
// 다른 탭에서 로그아웃했거나 세션이 만료되면 다음 요청에서 401이 온다. 일정 주기로 배지 숫자만 갱신한다.
const timer = setInterval(refreshCounts, 30000)
onUnmounted(() => {
  window.removeEventListener('hashchange', navigate)
  clearPageLoad()
  clearInterval(timer)
  clearTimeout(postNoticeTimer)
  clearTimeout(toastTimer)
})
watchEffect(() => {
  const heading = session.user ? nav[page.value] || '게시물' : page.value === 'signup' ? '가입' : '로그인'
  document.title = heading + ' · tmi'
})
function retryPage() {
  window.location.reload()
}
beginPageLoad()
loadSession()

async function enter() {
  notify('')
  await loadSession()
  location.hash = '/home'
}
async function logout() {
  postDeleted.value = 0
  clearTimeout(postNoticeTimer)
  await signOut()
  location.hash = '/login'
}
// 서버가 모든 기기의 로그인을 끊었다. 화면도 로그인으로 돌려보낸다.
async function passwordChanged() {
  await logout()
  notify('비밀번호를 바꿨어요', '새 비밀번호로 로그인해 주세요.')
}
function notify(title, text = '') {
  clearTimeout(toastTimer)
  toast.value = title ? { title, text } : null
  toastTimer = setTimeout(() => { toast.value = null }, text ? 6000 : 3500)
}
function registered() {
  enter()
}

function showPostDeleted() {
  clearTimeout(postNoticeTimer)
  postDeleted.value += 1
  postNoticeTimer = setTimeout(() => { postDeleted.value = 0 }, 5000)
}
</script>

<template>
  <div class="toast" role="status">
    <div v-if="toast"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg><p><b>{{ toast.title }}</b>{{ toast.text }}</p></div>
  </div>
  <div v-if="pageStatus" class="page-status" role="status">
    <template v-if="pageStatus === 'loading'">
      <span class="spinner" aria-hidden="true"></span>로딩 중…
    </template>
    <template v-else>
      연결하지 못했어요.
      <button type="button" class="blue" @click="retryPage">다시 시도</button>
      <button type="button" aria-label="닫기" @click="clearPageLoad">×</button>
    </template>
  </div>
  <AuthView v-if="session.ready && !session.user" :key="route" :registering="page === 'signup'" @authenticated="enter" @registered="registered" />
  <div v-else-if="session.user" class="shell" :class="{ alerting, messaging: page === 'messages', setting: page === 'settings' }">
    <nav aria-label="주 메뉴" class="sidebar">
      <!-- #이 없는 주소라 브라우저가 페이지 전체를 새로 불러온다. 새로고침 없이 가는 길은 홈 메뉴다. -->
      <a class="logo" href="/" aria-label="tmi 홈 새로고침"><span>tmi<i>.</i></span></a>
      <a v-for="(label, id) in nav" :key="id" :href="menuLink(id)" :aria-label="label" :title="alerting ? label : null" :class="id" :aria-current="id === page ? 'page' : null">
        <UserAvatar v-if="id === 'profile'" :handle="session.user.handle" :name="session.user.nickname" :src="session.user.avatar_url || ''" />
        <i v-else class="icon">
          <UserIcon :name="id" />
          <b v-if="id === 'messages' && session.unreadMessages" class="count" :aria-label="'읽지 않은 메시지 ' + session.unreadMessages + '개'">{{ session.unreadMessages > 99 ? '99+' : session.unreadMessages }}</b>
          <b v-if="id === 'alerts' && session.unreadAlerts" class="dot" aria-label="새 알림"></b>
        </i>
        <span>{{ label }}</span>
      </a>
    </nav>
    <NotificationsPanel v-if="alerting" />
    <div class="content" :inert="alerting">
      <MessagesView v-if="page === 'messages'" :key="'messages'" :contact="param" />
      <ProfileView v-else-if="page === 'profile'" :key="route" :handle="param || session.user.handle" />
      <ComposeView v-else-if="page === 'create' || page === 'edit'" :key="route" :edit="page === 'edit'" :param="param" />
      <SettingsView v-else-if="page === 'settings'" :section="param" @notify="notify" @logout="logout" @password-changed="passwordChanged" />
      <FeedView v-else :key="route" :page="page === 'search' && !param ? 'explore' : alerting ? 'home' : page" :param="param" @logout="logout" @post-deleted="showPostDeleted" />
    </div>
    <div class="post-notice" role="status">
      <span v-if="postDeleted" :key="postDeleted"><span aria-hidden="true">✓</span> 게시물을 삭제했어요.</span>
    </div>
  </div>
</template>

<style scoped>
/* 화면 위에 잠깐 떴다 사라지는 알림 */
.toast { position: fixed; z-index: 6; inset: calc(20px + env(safe-area-inset-top)) 16px auto; display: flex; justify-content: center; pointer-events: none; }
.toast > div { display: flex; align-items: center; gap: 12px; padding: 14px 20px 14px 16px; border-radius: 14px; background: #202623; color: white; box-shadow: 0 8px 28px rgb(0 0 0 / .22); word-break: keep-all; animation: drop .25s cubic-bezier(.23, 1, .32, 1); }
.toast svg { flex: none; color: #9ce1be; }
.toast p { font-size: 13px; line-height: 1.5; }
.toast b { display: block; font-size: 15px; }
@keyframes drop { from { opacity: 0; transform: translateY(-16px); } }
@media (prefers-reduced-motion: reduce) { .toast > div { animation: none; } }
.post-notice {
  position: fixed;
  z-index: 6;
  inset-inline: 16px;
  bottom: calc(72px + env(safe-area-inset-bottom));
  display: flex;
  justify-content: center;
  pointer-events: none;
}
.post-notice > span {
  padding: 10px 16px;
  border-radius: 10px;
  background: #202623;
  color: white;
  box-shadow: 0 4px 14px rgb(0 0 0 / .18);
}
.post-notice [aria-hidden] { margin-inline-end: 4px; color: #9ce1be; }
@media (min-width: 721px) {
  .post-notice { justify-content: flex-end; inset-inline-end: 24px; bottom: 24px; }
}
</style>

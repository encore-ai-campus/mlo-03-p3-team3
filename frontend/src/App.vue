<script setup>
import { computed, onUnmounted, ref, watchEffect } from 'vue'
import AuthView from './views/auth/AuthView.vue'
import MessagesView from './views/chat/MessagesView.vue'
import SearchDrawer from './views/search/SearchDrawer.vue'
import ProfileView from './views/profile/ProfileView.vue'
import FeedView from './views/feed/FeedView.vue'
import ComposeView from './views/posts/ComposeView.vue'
import SettingsView from './views/profile/SettingsView.vue'
import SafetyView from './views/safety/SafetyView.vue'
import UserIcon from './components/common/UserIcon.vue'
import UserAvatar from './components/common/UserAvatar.vue'
import { session, loadSession, refreshCounts, signOut } from './stores/session'
import './assets/user.css'

const nav = { home: '홈', search: '검색', create: '만들기', messages: '메시지', safety: '안전 센터', profile: '프로필', settings: '설정' }
const route = ref(location.hash)
const notice = ref('')
const page = computed(() => route.value.split('/')[1] || 'home')
const param = computed(() => {
  try { return decodeURIComponent(route.value.split('/')[2] || '') }
  catch { return '' }
})
const searching = computed(() => page.value === 'search' && !param.value)

function navigate() {
  route.value = location.hash
  window.scrollTo(0, 0)
}
window.addEventListener('hashchange', navigate)
// 다른 탭에서 로그아웃했거나 세션이 만료되면 다음 요청에서 401이 온다. 일정 주기로 배지 숫자만 갱신한다.
const timer = setInterval(refreshCounts, 30000)
onUnmounted(() => {
  window.removeEventListener('hashchange', navigate)
  clearInterval(timer)
})
watchEffect(() => {
  const heading = session.user ? nav[page.value] || '게시물' : page.value === 'signup' ? '가입' : '로그인'
  document.title = heading + ' · tmi'
})
loadSession()

async function enter() {
  notice.value = ''
  await loadSession()
  location.hash = '/home'
}
async function logout() {
  await signOut()
  location.hash = '/login'
}
function registered() {
  notice.value = ''
  enter()
}
</script>

<template>
  <p v-if="!session.ready" class="center muted" role="status">불러오는 중…</p>
  <AuthView v-else-if="!session.user" :key="route" :registering="page === 'signup'" @authenticated="enter" @registered="registered">
    <span v-if="notice && page === 'login'" role="status">{{ notice }}</span>
  </AuthView>
  <div v-else class="shell" :class="{ compact: searching || page === 'messages', messaging: page === 'messages' }">
    <nav aria-label="주 메뉴" class="sidebar">
      <a class="logo" href="#/home" aria-label="tmi 홈"><span>tmi<i>.</i></span></a>
      <a v-for="(label, id) in nav" :key="id" :href="searching && id === 'search' ? '#/home' : '#/' + id" :aria-label="label" :title="label" :class="id" :aria-current="id === page ? 'page' : null">
        <UserAvatar v-if="id === 'profile'" :handle="session.user.handle" :name="session.user.nickname" />
        <UserIcon v-else :name="id" />
        <span>{{ label }}</span>
        <b v-if="id === 'messages' && session.unreadMessages" class="badge">{{ session.unreadMessages }}</b>
      </a>
    </nav>
    <SearchDrawer v-if="searching" />
    <div class="content" :inert="searching">
      <MessagesView v-if="page === 'messages'" :key="'messages'" :contact="param" />
      <ProfileView v-else-if="page === 'profile'" :key="route" :handle="param || session.user.handle" />
      <ComposeView v-else-if="page === 'create' || page === 'edit'" :key="route" :edit="page === 'edit'" :param="param" />
      <SettingsView v-else-if="page === 'settings'" @logout="logout" />
      <SafetyView v-else-if="page === 'safety'" />
      <FeedView v-else :key="route" :page="searching ? 'home' : page" :param="param" @logout="logout" />
    </div>
  </div>
</template>

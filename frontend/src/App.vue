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
import { state, me, inbox, storageWarning, loadStatus, restorePreview } from './stores/demo'
import './assets/user.css'

const nav = { home: '홈', search: '검색', create: '만들기', messages: '메시지', safety: '안전 센터', profile: '프로필', settings: '설정' }
const route = ref(location.hash)
const notice = ref('')
const page = computed(() => route.value.split('/')[1] || 'home')
const param = computed(() => {
  try { return decodeURIComponent(route.value.split('/')[2] || '') }
  catch { return '' }
})
const unread = computed(() => inbox.value.filter(item => !item.read && item.recipient === state.current).length)
const searching = computed(() => page.value === 'search' && !param.value)

function navigate() {
  route.value = location.hash
  window.scrollTo(0, 0)
}
window.addEventListener('hashchange', navigate)
onUnmounted(() => window.removeEventListener('hashchange', navigate))
watchEffect(() => {
  const heading = me.value ? nav[page.value] || '게시물' : page.value === 'signup' ? '가입' : '로그인'
  document.title = heading + ' · tmi'
})

function enter(handle) {
  state.current = handle
  notice.value = ''
  location.hash = '/home'
}
function logout() {
  state.current = ''
  location.hash = '/login'
}
function registered() {
  notice.value = '가입이 완료되었습니다. 로그인해 주세요.'
  location.hash = '/login'
}
</script>

<template>
  <section v-if="loadStatus.error" class="center stack">
    <p role="alert">이 탭에 저장된 사용자 정보와 목록을 불러오지 못했어요.</p>
    <button class="primary" @click="restorePreview">다시 시도</button>
    <p>오류가 계속되면 새 탭에서 미리보기를 열어 주세요.</p>
  </section>
  <AuthView v-else-if="!me" :key="route" :registering="page === 'signup'" @authenticated="enter" @registered="registered">
    <span v-if="notice && page === 'login'" role="status">{{ notice }}</span>
  </AuthView>
  <div v-else class="shell" :class="{ compact: searching || page === 'messages', messaging: page === 'messages' }">
    <nav aria-label="주 메뉴" class="sidebar">
      <a class="logo" href="#/home" aria-label="tmi 홈"><UserIcon name="comment" /><span>tmi<i>.</i></span></a>
      <a v-for="(label, id) in nav" :key="id" :href="searching && id === 'search' ? '#/home' : '#/' + id" :aria-label="label" :title="label" :class="id" :aria-current="id === page ? 'page' : null">
        <UserAvatar v-if="id === 'profile'" :handle="state.current" />
        <UserIcon v-else :name="id" />
        <span>{{ label }}</span>
        <b v-if="id === 'messages' && unread" class="badge">{{ unread }}</b>
      </a>
    </nav>
    <SearchDrawer v-if="searching" />
    <div class="content" :inert="searching">
      <p v-if="storageWarning.message" role="alert">{{ storageWarning.message }}</p>
      <MessagesView v-if="page === 'messages'" :contact="param" />
      <ProfileView v-else-if="page === 'profile'" :key="route" :handle="param || state.current" />
      <ComposeView v-else-if="page === 'create' || page === 'edit'" :key="route" :edit="page === 'edit'" :param="param" />
      <SettingsView v-else-if="page === 'settings'" @logout="logout" />
      <SafetyView v-else-if="page === 'safety'" />
      <FeedView v-else :key="route" :page="searching ? 'home' : page" :param="param" @logout="logout" />
    </div>
  </div>
</template>

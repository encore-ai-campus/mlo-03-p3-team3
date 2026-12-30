<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { api } from '../../api/admin/session'
import { resetReviewKeys } from '../../api/admin/creators'
import AdminLayout from '../../layouts/AdminLayout.vue'
import LoginView from './LoginView.vue'

const session = ref(null)
const error = ref('')
const ready = ref(false)
const needsLogin = ref(false)

function expired() {
  // 세션이 끝나면 심사 재시도 키를 버린다. 다음 사람이 같은 탭에서 이전 키를 쓰지 않게 한다.
  resetReviewKeys()
  session.value = null
  needsLogin.value = true
}

async function load() {
  error.value = ''
  ready.value = false
  try {
    const next = await api('admin/access')
    // 새로 로그인했거나 세션을 다시 확인하면 이전 세션의 키를 남기지 않는다.
    resetReviewKeys()
    session.value = next
    needsLogin.value = false
  } catch (err) {
    if (err.status === 401) expired()
    else {
      // 권한이 없는 계정이면 로그인 화면 대신 이유를 보여 준다.
      needsLogin.value = false
      error.value = err.message
    }
  } finally {
    ready.value = true
  }
}

async function logout() {
  try {
    await api('auth/logout', {method:'POST'})
    expired()
  } catch (err) {
    error.value = err.message
  }
}
onMounted(() => {
  window.addEventListener('admin-expired', expired)
  load()
})
onUnmounted(() => window.removeEventListener('admin-expired', expired))
</script>

<template>
  <LoginView v-if="needsLogin" @entered="load" />
  <section v-else-if="error" class="stop" role="alert">
    <h1>관제 화면을 열 수 없습니다</h1>
    <p>{{ error }}</p>
    <button @click="load">다시 시도</button>
    <button @click="logout">다른 계정으로 로그인</button>
  </section>
  <p v-else-if="!ready" class="stop" role="status">접근 권한 확인 중…</p>
  <AdminLayout v-else-if="session" :session="session" @logout="logout" />
</template>

<style scoped>
.stop { max-width: 26rem; margin: 18dvh auto 0; padding: 0 20px; font: 14px/1.6 'Noto Sans KR', system-ui, sans-serif; color: #1c2025; }
.stop h1 { margin: 0; font-size: 22px; letter-spacing: -.035em; }
.stop button { margin-right: 8px; padding: 9px 14px; border: 1px solid #d2d7de; border-radius: 8px; background: white; font: inherit; font-weight: 500; cursor: pointer; }
</style>

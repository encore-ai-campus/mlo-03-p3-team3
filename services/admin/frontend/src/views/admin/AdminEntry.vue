<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { api, login } from '../../api/admin/session'
import AdminLayout from '../../layouts/AdminLayout.vue'

const session = ref(null)
const error = ref('')
const ready = ref(false)
const email = ref('')
const password = ref('')
const busy = ref(false)
const needsLogin = ref(false)

function expired() {
  session.value = null
  needsLogin.value = true
}

async function load() {
  error.value = ''
  ready.value = false
  try {
    session.value = await api('admin/access')
    needsLogin.value = false
  } catch (err) {
    if (err.status === 401) expired()
    else error.value = err.message
  } finally {
    ready.value = true
  }
}
async function submit() {
  busy.value = true
  error.value = ''
  try {
    await login(email.value, password.value)
    password.value = ''
    await load()
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = false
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
  <form v-if="ready && needsLogin" class="console-login" @submit.prevent="submit">
    <h1>TMI 관리자</h1>
    <p v-if="error" role="alert">{{ error }}</p>
    <label for="admin-email">이메일</label>
    <input id="admin-email" v-model.trim="email" autocomplete="username" required>
    <label for="admin-password">비밀번호</label>
    <input id="admin-password" v-model="password" type="password" autocomplete="current-password" required>
    <button :disabled="busy">로그인</button>
  </form>
  <section v-else-if="error" role="alert">
    <p>{{ error }}</p>
    <button @click="load">다시 시도</button>
    <button @click="logout">로그아웃</button>
  </section>
  <p v-else-if="!ready" role="status">접근 권한 확인 중…</p>
  <AdminLayout v-else-if="session" :session="session" @logout="logout" />
</template>

<style scoped>
.console-login {
  display: grid;
  gap: .75rem;
  max-width: 22rem;
  margin: 4rem auto;
  padding: 1rem;
}
</style>

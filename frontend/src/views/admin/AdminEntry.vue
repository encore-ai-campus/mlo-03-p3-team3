<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { api } from '../../api/admin/session'
import AdminLayout from '../../layouts/AdminLayout.vue'

const session = ref(null)
const error = ref('')
const ready = ref(false)

function expired() {
  session.value = null
  location.replace('/#/login')
}

async function load() {
  error.value = ''
  ready.value = false
  try {
    session.value = await api('admin/access')
  } catch (err) {
    if (err.status !== 401) error.value = err.message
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
  <section v-if="error" role="alert">
    <p>{{ error }}</p>
    <button @click="load">다시 시도</button>
    <button @click="logout">로그아웃</button>
    <a href="/">홈으로</a>
  </section>
  <p v-else-if="!ready" role="status">접근 권한 확인 중…</p>
  <AdminLayout v-else-if="session" :session="session" @logout="logout" />
</template>

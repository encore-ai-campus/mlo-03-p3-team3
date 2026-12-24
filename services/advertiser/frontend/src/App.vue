<script setup>
import { onMounted, ref } from 'vue'
import { campaigns, login, logout } from './api'

const email = ref('')
const password = ref('')
const result = ref(null)
const busy = ref(false)
const needsLogin = ref(false)
const error = ref('')

async function load() {
  result.value = await campaigns()
  needsLogin.value = false
}

async function run(action) {
  busy.value = true
  error.value = ''
  try {
    await action()
  } catch (err) {
    if (err.status === 401) {
      if (needsLogin.value) error.value = err.message
      needsLogin.value = true
      result.value = null
    } else {
      error.value = err.message
    }
  } finally {
    busy.value = false
  }
}

function submit() {
  return run(async () => {
    await login(email.value, password.value)
    password.value = ''
    needsLogin.value = false
    await load()
  })
}

function signOut() {
  return run(async () => {
    await logout()
    result.value = null
    needsLogin.value = true
  })
}

onMounted(() => run(load))
</script>

<template>
  <section class="portal">
    <h1>TMI 광고주</h1>
    <p v-if="busy" role="status">불러오는 중…</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <form v-if="needsLogin" @submit.prevent="submit">
      <label for="email">이메일</label>
      <input id="email" v-model.trim="email" type="email" autocomplete="username" required>
      <label for="password">비밀번호</label>
      <input id="password" v-model="password" type="password" autocomplete="current-password" required>
      <button :disabled="busy">로그인</button>
    </form>
    <template v-else>
      <button v-if="result || error" :disabled="busy" @click="signOut">로그아웃</button>
      <template v-if="result">
        <h2>{{ result.advertiser }} 캠페인</h2>
        <ul v-if="result.items.length">
          <li v-for="item in result.items" :key="item.id">{{ item.name }} · {{ item.status }}</li>
        </ul>
        <p v-else>등록된 캠페인이 없습니다.</p>
      </template>
    </template>
  </section>
</template>

<style scoped>
.portal { max-width: 40rem; margin: 3rem auto; padding: 0 1rem; }
form { display: grid; gap: .75rem; max-width: 22rem; }
</style>

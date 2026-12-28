<script setup>
import { ref } from 'vue'
import { api } from '../../api/admin/session'

const emit = defineEmits(['done'])
const handle = ref('')
const name = ref('')
const error = ref('')
const busy = ref(false)

async function register() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const id = handle.value.trim().replace(/^@/, '')
    await api('admin/advertisers', { method: 'POST', body: { handle: id, name: name.value } })
    handle.value = name.value = ''
    emit('done', `@${id} 회원을 광고주로 등록했습니다.`)
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <article class="panel stack">
    <div><h2>광고주 등록</h2><p class="muted">등록한 회원에게만 SNS의 광고 메뉴와 광고주 사이트가 열립니다.</p></div>
    <form class="tools" @submit.prevent="register">
      <input v-model="handle" aria-label="회원 아이디" placeholder="회원 아이디" maxlength="21" required>
      <input v-model.trim="name" aria-label="광고주 이름" placeholder="광고주 이름" maxlength="100" required>
      <button class="primary" :disabled="busy">광고주 등록</button>
    </form>
    <p v-if="error" role="alert">{{ error }}</p>
  </article>
</template>
<style scoped>
input { flex: 1; min-width: 150px; }
</style>

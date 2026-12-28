<script setup>
import { ref } from 'vue'
import { changePassword } from '../api'

defineProps({ email: { type: String, required: true } })
const emit = defineEmits(['expired'])
const current = ref('')
const next = ref('')
const repeat = ref('')
const busy = ref(false)
const error = ref('')
const notice = ref('')

async function submit() {
  if (busy.value) return
  error.value = ''
  notice.value = ''
  if (next.value !== repeat.value) {
    error.value = '새 비밀번호가 서로 달라요.'
    return
  }
  busy.value = true
  try {
    await changePassword(current.value, next.value)
    current.value = next.value = repeat.value = ''
    notice.value = '비밀번호를 바꿨어요. 다른 기기에서는 다시 로그인해야 해요.'
  } catch (err) {
    if (err.status === 401) emit('expired')
    else error.value = err.message
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <form class="form" aria-labelledby="password-heading" @submit.prevent="submit">
    <div><h2 id="password-heading">비밀번호 변경</h2><p class="sub">tmi 로그인 비밀번호도 함께 바뀌어요.</p></div>
    <input type="email" :value="email" autocomplete="username" hidden readonly>
    <label class="field"><span>현재 비밀번호</span><input v-model="current" type="password" autocomplete="current-password" maxlength="64" required></label>
    <label class="field"><span>새 비밀번호</span><input v-model="next" type="password" autocomplete="new-password" minlength="8" maxlength="64" required><small>8자 이상</small></label>
    <label class="field"><span>새 비밀번호 확인</span><input v-model="repeat" type="password" autocomplete="new-password" maxlength="64" required></label>
    <p v-if="error" class="alert" role="alert">{{ error }}</p>
    <p class="notice" role="status">{{ notice }}</p>
    <button class="btn pri" :disabled="busy">{{ busy ? '바꾸는 중…' : '비밀번호 변경' }}</button>
  </form>
</template>
<style scoped>
form { max-width: 440px; margin-top: 40px; padding-top: 32px; border-top: 1px solid var(--line); }
.sub { margin-top: 4px; }
.form .notice { margin: 0; }
.btn.pri { justify-self: start; }
</style>

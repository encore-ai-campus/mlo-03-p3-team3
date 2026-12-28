<script setup>
import { ref } from 'vue'
import { editProfile, profile } from '../api'
import { changed } from '../campaign'
import PasswordForm from '../components/PasswordForm.vue'

const emit = defineEmits(['changed', 'expired', 'password-changed'])
const data = ref(null)
const form = ref(null)
const busy = ref(false)
const error = ref('')
const notice = ref('')

const fill = row => ({ company_name: row.company_name, contact_name: row.contact_name ?? '', contact_phone: row.contact_phone ?? '' })
function show(row) {
  data.value = row
  form.value = fill(row)
}
async function run(work) {
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    await work()
  } catch (err) {
    if (err.status === 401) emit('expired')
    else error.value = err.message
  } finally {
    busy.value = false
  }
}
const load = () => run(async () => show(await profile()))
const save = () => run(async () => {
  const body = changed(form.value, fill(data.value))
  if (!Object.keys(body).length) {
    notice.value = '바뀐 내용이 없어요.'
    return
  }
  show(await editProfile(body))
  notice.value = '저장했어요.'
  emit('changed', data.value.company_name)
})
load()
</script>
<template>
  <section>
    <h1>내 정보</h1>
    <div v-if="error" class="alert" role="alert">{{ error }} <button v-if="!data" class="btn line" @click="load">다시 시도</button></div>
    <div v-if="!data && !error" class="skeleton" role="status" aria-label="내 정보를 불러오는 중"></div>
    <form v-if="data" class="form" @submit.prevent="save">
      <label class="field"><span>회사 이름</span><input v-model.trim="form.company_name" required maxlength="100" autocomplete="organization"></label>
      <label class="field"><span>담당자 이름</span><input v-model.trim="form.contact_name" maxlength="50" autocomplete="name"></label>
      <label class="field"><span>담당자 전화번호</span><input v-model.trim="form.contact_phone" type="tel" maxlength="20" pattern="[0-9+\(\) \-]*" title="숫자와 +, -, 괄호만 쓸 수 있어요" autocomplete="tel"></label>
      <label class="field"><span>로그인 이메일</span><input :value="data.email" disabled><small>이메일은 바꿀 수 없어요.</small></label>
      <p class="notice" role="status">{{ notice }}</p>
      <button class="btn pri" :disabled="busy">{{ busy ? '저장하는 중…' : '저장' }}</button>
    </form>
    <PasswordForm v-if="data" :email="data.email" @done="emit('password-changed')" @expired="emit('expired')" />
  </section>
</template>
<style scoped>
.alert, form, .skeleton { margin-top: 24px; }
.skeleton { height: 360px; }
form { max-width: 440px; }
.form .notice { margin: 0; }
.btn.pri { justify-self: start; }
</style>

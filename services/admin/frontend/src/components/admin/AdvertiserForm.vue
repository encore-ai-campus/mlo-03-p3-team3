<script setup>
import { nextTick, ref } from 'vue'
import { api } from '../../api/admin/session'
import { useSubmit } from '../../api/admin/submit'

const emit = defineEmits(['done'])
const KINDS = { member: '가입한 회원 등록', account: '새 계정 만들기' }
const kind = ref('member')
const blank = () => ({ email: '', handle: '', name: '' })
const form = ref(blank())
const { busy, error, submit } = useSubmit()
// 임시 비밀번호는 여기에만 있다. 화면을 떠나면 다시 볼 수 없다.
const made = ref(null)
const copied = ref('')
const result = ref(null)

function pick(key) {
  kind.value = key
  error.value = ''
}
const save = () => submit(async () => {
  const body = { handle: form.value.handle.trim().replace(/^@/, ''), name: form.value.name.trim() }
  if (kind.value === 'member') {
    await api('admin/advertisers', { method: 'POST', body })
    form.value = blank()
    emit('done', `@${body.handle} 회원을 광고주로 등록했습니다.`)
    return
  }
  const email = form.value.email.trim()
  const row = await api('admin/advertisers/accounts', { method: 'POST', body: { ...body, email } })
  made.value = { email: email.toLowerCase(), handle: row.handle, name: row.name, password: row.temporary_password }
  form.value = blank()
  copied.value = ''
  emit('done', `${row.name} 계정을 만들었습니다.`)
  nextTick(() => result.value?.focus())
})
async function copy() {
  try {
    await navigator.clipboard.writeText(`이메일: ${made.value.email}\n임시 비밀번호: ${made.value.password}`)
    copied.value = '복사했습니다.'
  } catch {
    copied.value = '복사하지 못했습니다. 직접 선택해 복사하세요.'
  }
}
</script>
<template>
  <article v-if="made" ref="result" class="panel stack" tabindex="-1" aria-labelledby="made-heading">
    <div><h2 id="made-heading">{{ made.name }} 계정을 만들었습니다</h2>
      <p class="muted">SNS와 광고주 사이트에 같은 이메일과 비밀번호로 로그인합니다.</p></div>
    <dl>
      <dt>이메일</dt><dd>{{ made.email }}</dd>
      <dt>아이디</dt><dd>@{{ made.handle }}</dd>
      <dt>임시 비밀번호</dt><dd><code>{{ made.password }}</code></dd>
    </dl>
    <p class="notice warn">임시 비밀번호는 지금만 볼 수 있습니다. 광고주에게 전달하고, 로그인한 뒤 광고주 사이트의 내 정보에서 바꾸도록 안내하세요.</p>
    <div class="tools">
      <button class="primary" @click="copy">로그인 정보 복사</button>
      <button @click="made = null">전달했으면 닫기</button>
      <span role="status">{{ copied }}</span>
    </div>
  </article>
  <article v-else class="panel stack">
    <div class="line"><h2>광고주 추가</h2>
      <div class="segment" role="group" aria-label="추가 방법"><button v-for="(name, key) in KINDS" :key="key" :aria-pressed="kind === key" :disabled="busy" @click="pick(key)">{{ name }}</button></div></div>
    <p class="muted">{{ kind === 'member' ? 'SNS에 이미 가입한 회원을 광고주로 등록합니다.' : 'SNS에 가입하지 않은 광고주의 계정을 새로 만들고 임시 비밀번호를 발급합니다.' }}</p>
    <form :class="{ wide: kind === 'account' }" @submit.prevent="save">
      <label v-if="kind === 'account'">이메일<input v-model="form.email" type="email" maxlength="255" autocomplete="off" required placeholder="로그인할 때 쓰는 이메일"></label>
      <label>아이디<input v-model="form.handle" maxlength="21" autocomplete="off" required placeholder="예: sodam_cafe"></label>
      <label>광고주 이름<input v-model="form.name" :maxlength="kind === 'member' ? 100 : 30" autocomplete="off" required placeholder="광고에 보이는 이름"></label>
      <button class="primary" :disabled="busy">{{ kind === 'member' ? '광고주 등록' : '계정 만들기' }}</button>
    </form>
    <p v-if="error" role="alert">{{ error }}</p>
  </article>
</template>
<style scoped>
form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)) auto; align-items: end; gap: 12px; }
form.wide { grid-template-columns: repeat(3, minmax(0, 1fr)) auto; }
label { display: grid; gap: 6px; font-weight: 500; }
input { width: 100%; }
dl { display: grid; grid-template-columns: 120px minmax(0, 1fr); gap: 10px 16px; margin: 0; }
dt { color: var(--muted); }
dd { margin: 0; font-weight: 600; overflow-wrap: anywhere; }
code { font: inherit; user-select: all; }
.notice { padding: 10px 12px; border-radius: 8px; }
article:focus { outline: none; }
@media (max-width: 850px) { form, form.wide { grid-template-columns: minmax(0, 1fr); } }
</style>

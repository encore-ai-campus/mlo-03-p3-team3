<script setup>
import { nextTick, ref } from 'vue'
import { api } from '../../../api/admin/session'
defineOptions({ name: 'ConsoleNewAdvertiser' })

const blank = () => ({ email: '', handle: '', name: '' })
const form = ref(blank())
const error = ref('')
const busy = ref(false)
// 임시 비밀번호는 여기에만 있다. 화면을 떠나면 다시 볼 수 없다.
const made = ref(null)
const copied = ref('')
const result = ref(null)

async function open() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const body = { ...form.value, handle: form.value.handle.trim().replace(/^@/, '') }
    const row = await api('admin/advertisers/accounts', { method: 'POST', body })
    made.value = { email: body.email.trim().toLowerCase(), handle: row.handle, name: row.name, password: row.temporary_password }
    form.value = blank()
    copied.value = ''
    nextTick(() => result.value?.focus())
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = false
  }
}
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
  <section class="stack">
    <article v-if="made" ref="result" class="panel stack" tabindex="-1" aria-labelledby="made-heading">
      <div><h2 id="made-heading">{{ made.name }} 계정을 만들었습니다</h2>
        <p class="muted">SNS와 광고주 사이트에 같은 이메일과 비밀번호로 로그인합니다.</p></div>
      <dl>
        <dt>이메일</dt><dd>{{ made.email }}</dd>
        <dt>아이디</dt><dd>@{{ made.handle }}</dd>
        <dt>임시 비밀번호</dt><dd><code>{{ made.password }}</code></dd>
      </dl>
      <p class="notice warn">임시 비밀번호는 지금만 볼 수 있습니다. 광고주에게 전달하고, 로그인한 뒤 광고주 사이트의 내 정보에서 바꾸도록 안내하세요.</p>
      <div class="actions">
        <button class="primary" @click="copy">로그인 정보 복사</button>
        <button @click="made = null">하나 더 만들기</button>
        <a href="#advertisers">광고주 목록 보기</a>
      </div>
      <p role="status">{{ copied }}</p>
    </article>
    <article v-else class="panel stack">
      <div><h2>광고주 계정 만들기</h2>
        <p class="muted">SNS에 가입하지 않은 광고주의 계정을 새로 만듭니다. 이미 가입한 회원은 <a href="#advertisers">광고주</a>에서 등록하세요.</p></div>
      <form class="stack" @submit.prevent="open">
        <label>이메일<input v-model="form.email" type="email" maxlength="255" autocomplete="off" required placeholder="로그인할 때 쓰는 이메일"></label>
        <label>아이디<input v-model="form.handle" maxlength="21" autocomplete="off" required aria-describedby="handle-help" placeholder="예: sodam_cafe"></label>
        <p id="handle-help" class="muted">영문 소문자, 숫자, 밑줄(_)로 3~20자</p>
        <label>광고주 이름<input v-model="form.name" maxlength="30" autocomplete="off" required placeholder="SNS 프로필과 광고주 목록에 보이는 이름"></label>
        <p v-if="error" role="alert">{{ error }}</p>
        <div><button class="primary" :disabled="busy">{{ busy ? '만드는 중…' : '계정 만들기' }}</button></div>
      </form>
    </article>
  </section>
</template>
<style scoped>
form { max-width: 480px; }
label { display: grid; gap: 6px; font-weight: 500; }
input { width: 100%; }
dl { display: grid; grid-template-columns: 120px minmax(0, 1fr); gap: 10px 16px; margin: 0; }
dt { color: var(--muted); }
dd { margin: 0; font-weight: 600; overflow-wrap: anywhere; }
code { font: inherit; user-select: all; }
.actions { display: grid; grid-template-columns: repeat(3, 160px); gap: 8px; }
.actions > * { display: grid; place-items: center; min-height: 42px; padding: 8px 12px; font-weight: 500; }
.actions a { color: inherit; background: white; border: 1px solid #d2d7de; border-radius: 8px; }
.actions a:hover { background: #edf3ff; }
@media (max-width: 850px) { .actions { grid-template-columns: minmax(0, 1fr); } .actions > * { min-height: 44px; } }
.notice { padding: 10px 12px; border-radius: 8px; }
article:focus { outline: none; }
#handle-help { margin-top: -8px; }
</style>

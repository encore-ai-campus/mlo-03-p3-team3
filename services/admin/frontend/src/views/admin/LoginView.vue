<script setup>
import { nextTick, ref } from 'vue'
import { login } from '../../api/admin/session'
import { groups, sections } from './sections'

const emit = defineEmits(['entered'])
const email = ref('')
const password = ref('')
const show = ref(false)
const busy = ref(false)
const error = ref('')
const alert = ref(null)

async function submit() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await login(email.value, password.value)
    password.value = ''
    emit('entered')
  } catch (err) {
    error.value = err.message
    await nextTick()
    alert.value?.focus()
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <div class="gate">
    <!-- 로그인하면 열리는 실제 관제 메뉴. 잠긴 모습이라 누를 수 없다. -->
    <aside aria-hidden="true">
      <div class="brand">tmi<span>.</span><small>통합 관제</small></div>
      <section v-for="(keys, group) in groups" :key="group">
        <h2>{{ group }}</h2>
        <p v-for="key in keys" :key="key">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path :d="sections[key][1]" /></svg>
          {{ sections[key][0] }}
          <svg class="lock" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"><path d="M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4" /></svg>
        </p>
      </section>
    </aside>
    <div class="desk">
      <form @submit.prevent="submit">
        <div class="brand small">tmi<span>.</span><small>통합 관제</small></div>
        <h1>운영자 로그인</h1>
        <p>맡은 역할에 따라 볼 수 있는 메뉴가 열립니다.</p>
        <div v-if="error" ref="alert" class="error" role="alert" tabindex="-1">{{ error }}</div>
        <label for="admin-email">이메일</label>
        <input id="admin-email" v-model.trim="email" autocomplete="username" maxlength="255" required>
        <label for="admin-password">비밀번호</label>
        <div class="password">
          <input id="admin-password" v-model="password" :type="show ? 'text' : 'password'" autocomplete="current-password" maxlength="64" required>
          <button type="button" :aria-pressed="show" aria-label="비밀번호 표시" @click="show = !show">{{ show ? '숨기기' : '보기' }}</button>
        </div>
        <button class="enter" :disabled="busy">{{ busy ? '확인 중…' : '로그인' }}</button>
        <p class="note">조치와 권한 변경은 로그인한 계정 이름으로 감사 기록에 남습니다.</p>
      </form>
    </div>
  </div>
</template>
<style scoped>
/* 로그인한 뒤의 관제 화면(admin.css)과 같은 폭·색을 써서 메뉴가 그 자리에서 열린 것처럼 이어진다. */
.gate {
  --accent: #0862fa; --line: #e2e5e9; --muted: #626871;
  position: fixed; inset: 0; overflow: auto; word-break: keep-all;
  display: grid; grid-template-columns: 248px minmax(0, 1fr);
  font: 14px/1.5 'Noto Sans KR', system-ui, sans-serif; letter-spacing: -.02em; color: #1c2025; background: #f0f2f5;
}
.gate * { box-sizing: border-box; }
h1, h2, p { margin: 0; }
aside { height: 100dvh; padding: 22px 12px; overflow: hidden; background: white; border-right: 1px solid var(--line); user-select: none; }
.brand { padding: 0 0 18px 14px; font: 900 34px/.98 system-ui; letter-spacing: -2px; }
.brand span { color: var(--accent); }
.brand small { display: block; font: 700 14px/1.8 'Noto Sans KR', sans-serif; letter-spacing: 0; }
.brand.small { display: none; padding-left: 0; }
aside section { margin-bottom: 14px; }
aside h2 { padding: 5px 12px; font-size: 13px; color: var(--muted); }
aside p { display: flex; align-items: center; gap: 11px; padding: 9px 12px; font-size: 15px; font-weight: 500; color: #878d94; }
.lock { margin-left: auto; }
.desk { display: grid; place-items: center; padding: 32px 20px; }
form { width: min(400px, 100%); display: flex; flex-direction: column; padding: 36px; border: 1px solid var(--line); border-radius: 14px; background: white; }
h1 { font-size: 24px; letter-spacing: -.035em; }
h1 + p { margin: 6px 0 14px; color: var(--muted); }
.error { margin-bottom: 4px; padding: 10px 12px; border-radius: 8px; background: #fdeef0; color: #ad2436; }
label { margin: 14px 0 6px; font-size: 13px; font-weight: 700; }
input { width: 100%; height: 46px; padding: 0 12px; border: 1px solid #c3c9d1; border-radius: 8px; background: white; font: inherit; font-size: 16px; color: inherit; }
.password { position: relative; }
.password input { padding-right: 70px; }
button { border: 0; background: none; font: inherit; color: inherit; font-weight: 700; cursor: pointer; }
.password button { position: absolute; inset: 0 0 0 auto; padding: 0 14px; font-size: 13px; }
.enter { min-height: 46px; margin-top: 22px; border-radius: 8px; background: var(--accent); color: white; font-size: 15px; }
.enter:hover { background: #064ac8; }
.enter:disabled { opacity: .55; cursor: default; }
.note { margin-top: 16px; font-size: 13px; color: var(--muted); }
:focus-visible { outline: 3px solid #689dff; outline-offset: 2px; }
@media (max-width: 850px) {
  .gate { display: block; background: white; }
  aside { display: none; }
  .desk { min-height: 100dvh; }
  .brand.small { display: block; }
  form { padding: 0; border: 0; }
}
</style>

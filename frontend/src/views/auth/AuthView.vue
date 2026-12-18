<script setup>
import { computed, nextTick, ref } from 'vue'
import { account, login, signup } from '../../stores/demo'
import { api, landing, login as loginStaff } from '../../api/admin/session'

const props = defineProps({ registering: Boolean })
const emit = defineEmits(['authenticated', 'registered'])
const email = ref('')
const password = ref('')
const handle = ref('')
const nickname = ref('')
const show = ref(false)
const busy = ref(false)
const error = ref('')
const alert = ref(null)
const taken = computed(() => account(handle.value))
const staff = ref(false)
const localLogin = computed(() => import.meta.env.DEV && !props.registering)
const localAdmin = computed(() => localLogin.value && email.value === 'admin')
const info = ref('')
const notes = {
  소개: '관심 있는 이야기를 나누는 안전한 클린 SNS, tmi.',
  도움말: '미리보기로 시작하거나 이 탭에서 가입한 계정으로 로그인하세요.',
  개인정보처리방침: '이 시연에서는 입력한 이메일과 비밀번호 검증값, 활동 내역을 현재 브라우저 탭에만 저장합니다. 테스트용 정보를 사용해 주세요.',
  약관: '사용자 화면을 체험하는 시연입니다. 타인을 사칭하거나 민감한 정보를 입력하지 마세요.',
  '비밀번호 찾기': '이 탭에서 만든 테스트 계정만 사용할 수 있어요. 새 계정을 만들거나 미리보기로 시작해 주세요.',
}

async function submit() {
  if (busy.value) return
  error.value = ''
  busy.value = true
  try {
    const data = { email: email.value, password: password.value }
    if (props.registering) {
      const agreements = ['terms', 'privacy'].map(type => ({ type, version: '2026-12' }))
      await signup({ ...data, handle: handle.value, nickname: nickname.value, agreements })
      emit('registered')
    } else if (localAdmin.value || staff.value) {
      const user = await loginStaff(email.value, password.value)
      if (landing(user.role) !== '/admin') {
        await api('auth/logout', { method: 'POST' })
        throw new Error('운영 권한이 없는 계정입니다.')
      }
      location.assign('/admin')
    } else {
      emit('authenticated', await login(data))
    }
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
  <div class="auth">
    <div class="entry">
      <div v-if="!registering" class="collage" aria-hidden="true">
        <img src="../../assets/snow.svg" alt="">
        <img src="../../assets/cafe.svg" alt="">
        <img src="../../assets/bus.svg" alt="">
      </div>
      <div class="boxes">
        <form @submit.prevent="submit">
          <h1 class="logo">tmi<span>.</span></h1>
          <p v-if="registering">가입하고 친구들의 이야기를 받아보세요</p>
          <p v-else>관심 있는 이야기를 나누는<br>안전한 클린 SNS</p>
          <slot />
          <div v-if="error" ref="alert" role="alert" tabindex="-1">{{ error }}</div>
          <label for="email">{{ localLogin ? '아이디 또는 이메일' : '이메일' }}</label>
          <input id="email" v-model.trim="email" :type="localLogin ? 'text' : 'email'" autocomplete="username" maxlength="255" placeholder="jimin@example.com" required>
          <template v-if="registering">
            <label for="name">이름</label>
            <input id="name" v-model.trim="nickname" autocomplete="name" maxlength="30" pattern=".*\S.*" required>
            <label for="handle">사용자 이름</label>
            <input id="handle" v-model.trim="handle" autocomplete="username" pattern="[a-z0-9_]{3,20}" maxlength="20" :aria-invalid="!!taken" required>
            <small v-if="taken" role="alert">이미 사용 중인 사용자 이름이에요. 다른 이름을 입력해 주세요.</small>
            <small v-else>영문 소문자, 숫자, 밑줄로 3~20자.</small>
          </template>
          <label for="password">비밀번호</label>
          <div class="password">
            <input id="password" v-model="password" :type="show ? 'text' : 'password'" :autocomplete="registering ? 'new-password' : 'current-password'" :minlength="localAdmin ? 1 : 8" maxlength="64" required>
            <button type="button" @click="show = !show">{{ show ? '숨기기' : '보기' }}</button>
          </div>
          <template v-if="registering">
            <small>8자 이상, 숫자나 기호를 섞어 주세요.</small>
            <small>가입하면 tmi의 <button type="button" @click="info = '약관'">약관</button>과
              <button type="button" @click="info = '개인정보처리방침'">개인정보처리방침</button>에 동의하게 됩니다.</small>
          </template>
          <button class="primary" :disabled="busy || !!taken">{{ busy ? '처리 중…' : registering ? '가입' : '로그인' }}</button>
          <button v-if="!registering" type="button" class="forgot" :aria-pressed="staff" :disabled="busy" @click="staff = !staff; error = ''; password = ''">
            {{ staff ? '사용자 미리보기로 돌아가기' : '운영 계정으로 로그인' }}
          </button>
          <small v-if="staff || localAdmin">운영 계정은 서버에서 인증합니다.</small>
          <button v-if="!registering" type="button" class="forgot" @click="info = '비밀번호 찾기'">비밀번호를 잊으셨나요?</button>
        </form>
        <div class="switch">{{ registering ? '계정이 있으신가요?' : '계정이 없으신가요?' }}
          <a class="blue" :href="registering ? '#/login' : '#/signup'">{{ registering ? '로그인' : '가입하기' }}</a>
        </div>
        <button v-if="!registering" class="blue" @click="emit('authenticated', 'jimin_tmi')">미리보기로 시작</button>
        <small v-else>현재 탭에서만 사용하는 시연입니다. 테스트 정보를 입력해 주세요.</small>
      </div>
    </div>
    <footer>
      <button v-for="label in ['소개', '도움말', '개인정보처리방침', '약관']" :key="label" @click="info = label">{{ label }}</button>
      © 2026 tmi
    </footer>
    <div v-if="info" class="shade" @click.self="info = ''">
      <section class="dialog"><h2>{{ info }}</h2><p>{{ notes[info] }}</p><button class="primary" @click="info = ''">닫기</button></section>
    </div>
  </div>
</template>

<style scoped>
.auth { min-height: 100dvh; display: flex; flex-direction: column; }
.entry { flex: 1; display: flex; justify-content: center; align-items: center; gap: 48px; padding: 32px 12px; }
.collage { position: relative; width: 420px; height: 560px; }
.collage img { position: absolute; object-fit: cover; border-radius: 18px; border: 1px solid var(--line); box-shadow: 0 10px 30px #0001; }
.collage img:first-child { left: 0; top: 60px; width: 260px; height: 340px; transform: rotate(-6deg); }
.collage img:nth-child(2) { right: 0; top: 0; width: 250px; height: 330px; transform: rotate(5deg); }
.collage img:last-child { left: 80px; bottom: 0; width: 270px; height: 300px; box-shadow: 0 14px 40px #0002; }
.boxes { width: min(350px, 100%); display: grid; gap: 10px; }
form, .switch { border: 1px solid var(--line); }
form { padding: 40px 40px 28px; display: flex; flex-direction: column; gap: 8px; }
.logo { font-size: 48px; letter-spacing: -2.5px; text-align: center; }
form p { margin: 6px 0 18px; text-align: center; color: var(--muted); font-size: 15px; }
label { color: var(--muted); font-size: 12px; }
.password { position: relative; }
.password input { padding-right: 62px; }
.password button { position: absolute; inset: 0 12px 0 auto; font-weight: bold; }
.primary { margin-top: 14px; }
.forgot { margin-top: 12px; font-size: 13px; color: #00376b; }
.switch { padding: 22px; text-align: center; }
small button { color: #00376b; }
footer { display: flex; gap: 16px; justify-content: center; flex-wrap: wrap; color: var(--muted); font-size: 12px; padding: 22px; }
@media(max-width: 890px) { .collage { display: none; } }
@media(max-width: 400px) { form { padding: 24px; } }
</style>

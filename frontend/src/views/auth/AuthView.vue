<script setup>
import { computed, nextTick, ref } from 'vue'
import { auth } from '../../api/user'
import { landing, login } from '../../api/admin/session'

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
const localLogin = computed(() => import.meta.env.DEV && !props.registering)
const localAdmin = computed(() => localLogin.value && email.value === 'admin')
const info = ref('')
const notes = {
  소개: '관심 있는 이야기를 나누는 안전한 클린 SNS, tmi.',
  도움말: '가입한 이메일과 비밀번호로 로그인하세요. 운영 계정도 같은 화면에서 로그인하면 관리자 화면으로 이동합니다.',
  개인정보처리방침: '이메일은 로그인과 계정 보호에만 쓰고 다른 회원에게 보여 주지 않습니다. 비밀번호는 복원할 수 없는 형태로만 저장합니다.',
  약관: '타인을 사칭하거나 민감한 정보를 올리지 마세요. 신고가 접수된 콘텐츠는 운영 정책에 따라 숨김 처리될 수 있습니다.',
  '비밀번호 찾기': '비밀번호 재설정은 메일 발송 환경이 준비되면 제공할 예정이에요. 지금은 운영팀에 문의해 주세요.',
}

async function submit() {
  if (busy.value) return
  error.value = ''
  busy.value = true
  try {
    if (props.registering) {
      const agreements = ['terms', 'privacy'].map(type => ({ type, version: '2026-12' }))
      await auth.signup({
        email: email.value, password: password.value,
        handle: handle.value, nickname: nickname.value, agreements,
      })
      emit('registered')
    } else {
      const user = await login(email.value, password.value)
      if (landing(user.role) === '/admin') location.assign('/admin')
      else emit('authenticated')
    }
  } catch (err) {
    error.value = err.status === 409 ? '이미 사용 중인 이메일 또는 사용자 이름이에요.' : err.message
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
            <input id="handle" v-model.trim="handle" autocomplete="username" pattern="[a-z0-9_]{3,20}" maxlength="20" required>
            <small>영문 소문자, 숫자, 밑줄로 3~20자.</small>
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
          <button class="primary" :disabled="busy">{{ busy ? '처리 중…' : registering ? '가입' : '로그인' }}</button>
          <button v-if="!registering" type="button" class="forgot" @click="info = '비밀번호 찾기'">비밀번호를 잊으셨나요?</button>
        </form>
        <div class="switch">{{ registering ? '계정이 있으신가요?' : '계정이 없으신가요?' }}
          <a class="blue" :href="registering ? '#/login' : '#/signup'">{{ registering ? '로그인' : '가입하기' }}</a>
        </div>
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

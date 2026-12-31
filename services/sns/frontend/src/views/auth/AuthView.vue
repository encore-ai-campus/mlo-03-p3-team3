<script setup>
import { computed, nextTick, ref } from 'vue'
import { auth } from '../../api/user'
import { login } from '../../api/session'
import UserIcon from '../../components/common/UserIcon.vue'
import alley from '../../assets/login/alley.jpg'
import blossom from '../../assets/login/blossom.jpg'
import budgie from '../../assets/login/budgie.jpg'
import snowdog from '../../assets/login/snowdog.jpg'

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
  소개: '지금 뜨는 이야기를 깨끗하게 나누는 클린 SNS, tmi.',
  도움말: '가입한 이메일과 비밀번호로 로그인하세요.',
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
      await login(email.value, password.value)
      emit('authenticated')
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
  <div class="auth" :class="{ split: !registering }">
    <div v-if="!registering" class="hero">
      <h1 class="logo">tmi<span>.</span></h1>
      <div class="collage" aria-hidden="true">
        <img class="back" :src="alley" alt="">
        <span class="chip">1위 #첫눈</span>
        <img class="main" :src="snowdog" alt="">
        <div class="post">
          <img :src="blossom" alt="">
          <i></i><i></i>
        </div>
        <img class="face" :src="budgie" alt="">
        <span class="like"><UserIcon name="heart" /></span>
      </div>
      <p class="headline"><b>지금 뜨는</b><br>이야기를<br>깨끗하게 나누는 곳</p>
    </div>
    <div class="entry">
      <div class="boxes">
        <form @submit.prevent="submit">
          <h1 class="logo">tmi<span>.</span></h1>
          <p v-if="registering">가입하고 친구들의 이야기를 받아보세요</p>
          <p v-else>지금 뜨는 이야기를<br>깨끗하게 나누는 곳</p>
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
        <div v-if="registering" class="switch">계정이 있으신가요? <a class="blue" href="#/login">로그인</a></div>
        <a v-else class="outline" href="#/signup">새 계정 만들기</a>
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
.hero { display: none; }
.entry { flex: 1; display: flex; justify-content: center; align-items: center; padding: 32px 12px; }
.boxes { width: min(360px, 100%); display: grid; gap: 14px; }
form { display: flex; flex-direction: column; gap: 8px; }
.logo { font-size: 48px; letter-spacing: -2.5px; text-align: center; }
form p { margin: 6px 0 18px; text-align: center; color: var(--muted); font-size: 15px; }
label { color: var(--muted); font-size: 12px; }
form input { min-height: 48px; padding-inline: 14px; border-radius: 12px; background: white; }
.password { position: relative; }
.password input { padding-right: 62px; }
.password button { position: absolute; inset: 0 14px 0 auto; font-weight: bold; }
.primary, .outline { min-height: 46px; border-radius: 23px; }
.primary { margin-top: 14px; }
.forgot { margin-top: 12px; font-size: 13px; color: #00376b; }
.outline { display: flex; align-items: center; justify-content: center; margin-top: 24px; border: 1px solid var(--blue); color: var(--blue); font-weight: 700; }
.switch { padding: 8px; text-align: center; }
small button { color: #00376b; }
footer { display: flex; gap: 16px; justify-content: center; flex-wrap: wrap; color: var(--muted); font-size: 12px; padding: 22px; }
/* 넓은 화면의 로그인은 왼쪽에 소개, 오른쪽에 입력 칸을 둔다. */
@media(min-width: 1100px) {
  .split { display: grid; grid-template-columns: 1fr 480px; grid-template-rows: 1fr auto; }
  .split .hero { display: block; position: relative; grid-row: 1 / 3; border-right: 1px solid var(--line); overflow: hidden; }
  .split form .logo, .split form > p { display: none; }
  .hero .logo { position: absolute; left: 48px; top: 36px; font-size: 40px; }
  .headline { position: absolute; left: 48px; bottom: 48px; font-size: 44px; line-height: 1.25; font-weight: 700; letter-spacing: -.04em; }
  .headline b { color: var(--blue); }
  .collage { position: absolute; left: 58%; top: 44%; width: 500px; height: 540px; translate: -50% -50%; --size: 26px; }
  .collage > * { position: absolute; }
  .collage img { display: block; object-fit: cover; }
  .back { left: 0; top: 110px; width: 260px; aspect-ratio: 1; border-radius: 20px; }
  .chip { left: 14px; top: 124px; padding: 5px 12px; border-radius: 999px; background: var(--blue); color: white; font-size: 13px; font-weight: 700; }
  .main { right: 0; top: 0; width: 330px; aspect-ratio: 4 / 5; border-radius: 26px; box-shadow: 0 16px 40px #00000014; }
  .post { left: 70px; bottom: 0; width: 250px; display: grid; gap: 10px; padding: 12px 12px 16px; border-radius: 22px; background: white; box-shadow: 0 16px 40px #0000001f; }
  .post img { width: 100%; aspect-ratio: 4 / 3; border-radius: 12px; }
  .post i { height: 10px; border-radius: 5px; background: #eceef1; }
  .post i:last-child { width: 60%; }
  .face { left: 268px; bottom: -34px; width: 132px; aspect-ratio: 1; border-radius: 50%; border: 4px solid white; outline: 4px solid var(--blue); object-position: 30% 20%; }
  .like { right: -24px; top: 340px; width: 60px; height: 60px; border-radius: 50%; display: grid; place-items: center; background: var(--like); color: white; box-shadow: 0 8px 20px #ff304040; }
  .like :deep(svg) { width: 28px; height: 28px; fill: currentColor; }
}
@media(min-width: 1100px) and (max-width: 1359px) { .collage { scale: .8; } }
@media(max-width: 400px) { .entry { padding-inline: 24px; } }
</style>

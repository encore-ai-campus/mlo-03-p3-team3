<script setup>
import { computed, ref, watch } from 'vue'
import { ads, posts, safety, REPORT_REASONS } from '../../api/user'
import { useAdExposure, useCover } from '../../composables/exposure'
import PostMedia from '../../components/common/PostMedia.vue'
import ProfileHover from '../../components/common/ProfileHover.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'
import UserIcon from '../../components/common/UserIcon.vue'
import { adLink } from './list'

const props = defineProps({
  ad: { type: Object, required: true },
  surface: { type: String, required: true },
  position: { type: Number, required: true },
})
const emit = defineEmits(['hidden'])
const creative = computed(() => props.ad.creative)
const landing = computed(() => creative.value.landing)
const link = computed(() => adLink(landing.value))
const caption = computed(() => [creative.value.headline, creative.value.body].filter(Boolean).join('\n'))
const image = computed(() => ({ title: creative.value.headline, images: creative.value.image_url ? [creative.value.image_url] : [] }))

// 좋아요·댓글·저장을 하는 글. 서버가 준비하지 못했으면 없다.
const post = ref(props.ad.post && { ...props.ad.post })
const postError = ref('')

const card = ref(null)
const menu = ref('')
const menuBox = ref(null)
const reason = ref(null)
const error = ref('')
const busy = ref(false)
// 비용은 광고가 연결한 곳을 눌렀을 때만 든다. 광고주 이름은 프로필로 연결한 광고에서만 같은 곳이다.
const { end, click } = useAdExposure(card, () => ({
  ad: { token: props.ad.impression_token, creative_id: creative.value.id }, surface: props.surface, position: props.position,
}))
useCover(() => menu.value)

const burst = ref(false)
async function like() {
  const on = !post.value.liked_by_me
  burst.value = on
  const show = liked => {
    post.value.liked_by_me = liked
    post.value.like_count += liked ? 1 : -1
  }
  await change(() => posts.like(post.value.id, on), () => show(on), () => show(!on))
}
async function bookmark() {
  const on = !post.value.bookmarked_by_me
  await change(() => posts.bookmark(post.value.id, on), () => { post.value.bookmarked_by_me = on }, () => { post.value.bookmarked_by_me = !on })
}
// 먼저 바꿔 보여 주고, 저장하지 못하면 되돌린다.
async function change(send, show, undo) {
  postError.value = ''
  show()
  try {
    await send()
  } catch (err) {
    undo()
    postError.value = err.message
  }
}
async function attempt(action) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await action()
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = false
  }
}
function open(name) {
  error.value = ''
  menu.value = name
}
function openWhy() {
  open('이 광고가 보이는 이유')
  if (!reason.value) attempt(async () => { reason.value = await ads.why(props.ad.impression_token) })
}
async function finish(state) {
  await ads.hide(creative.value.id, true)
  menu.value = ''
  end('removed')
  emit('hidden', state)
}
const hide = () => attempt(() => finish('hidden'))
const report = code => attempt(async () => {
  const target = landing.value.type === 'post'
    ? { target_type: 'post', target_id: landing.value.post_id }
    : { target_type: 'user', target_handle: landing.value.handle }
  try {
    await safety.report({ ...target, reason_code: code })
  } catch (err) {
    // 이미 신고한 광고도 숨긴다.
    if (err.status !== 409) throw err
  }
  await finish('reported')
})

// 게시물 메뉴처럼 열면 메뉴 안으로, 닫으면 눌렀던 버튼으로 포커스를 옮긴다.
let opener = null
watch(menu, (now, before) => {
  if (!before) opener = document.activeElement
  if (now) menuBox.value?.focus()
  else opener?.focus({ preventScroll: true })
}, { flush: 'post' })
</script>
<template>
  <article ref="card" :aria-label="landing.handle + '의 광고'">
    <div class="row author">
      <ProfileHover :handle="landing.handle"><a class="row" :href="'#/profile/' + landing.handle" @click="landing.type === 'profile' && click()"><UserAvatar :handle="landing.handle" :src="landing.avatar_url || ''" /><b>{{ landing.handle }}</b></a></ProfileHover>
      <button class="label" aria-haspopup="dialog" aria-label="광고, 이 광고가 보이는 이유" @click="openWhy">{{ ad.label }}</button>
      <button class="more" aria-label="광고 옵션" aria-haspopup="dialog" @click="open('광고 옵션')">•••</button>
    </div>
    <div class="visual">
      <a :href="link.href" :target="link.target" :rel="link.rel" tabindex="-1" aria-hidden="true" @click="click"><PostMedia :post="image" thumbnail /></a>
      <a class="visit" :href="link.href" :target="link.target" :rel="link.rel" @click="click">{{ link.label }}<span aria-hidden="true">›</span></a>
    </div>
    <div v-if="post" class="actions">
      <div class="row">
        <button aria-label="좋아요" :class="{ burst }" :aria-pressed="post.liked_by_me" @click="like"><UserIcon name="heart" /></button>
        <span v-if="post.like_count" class="num" :aria-label="'좋아요 ' + post.like_count + '개'">{{ post.like_count }}</span>
        <a class="talk" :href="'#/post/' + post.id" :aria-label="post.comment_count ? '댓글 ' + post.comment_count + '개 보기' : '댓글 보기'"><UserIcon name="comment" /><span v-if="post.comment_count" class="num">{{ post.comment_count }}</span></a>
        <button aria-label="저장" :aria-pressed="post.bookmarked_by_me" @click="bookmark"><UserIcon name="saved" /></button>
      </div>
    </div>
    <!-- 게시물처럼 계정 이름 옆에 제목을 잇고, 문구는 다음 줄에 적는다. -->
    <p class="copy"><a class="by" :href="'#/profile/' + landing.handle" @click="landing.type === 'profile' && click()">{{ landing.handle }}</a><a :href="link.href" :target="link.target" :rel="link.rel" @click="click">{{ caption }}</a></p>
    <p v-if="postError" role="alert">{{ postError }}</p>
    <div v-if="menu" class="shade" @click.self="menu = ''" @keydown.esc.stop.prevent="menu = ''">
      <section ref="menuBox" tabindex="-1" class="dialog" :class="{ options: menu === '광고 옵션', why: menu === '이 광고가 보이는 이유' }" role="dialog" aria-modal="true" :aria-label="menu">
        <template v-if="menu === '광고 옵션'">
          <button class="danger" :disabled="busy" @click="hide">광고 숨기기</button>
          <button class="danger" @click="open('광고 신고')">광고 신고</button>
          <button @click="openWhy">이 광고가 보이는 이유</button>
          <a :href="'#/profile/' + landing.handle">광고주 프로필 보기</a>
          <button @click="menu = ''">취소</button>
        </template>
        <template v-else-if="menu === '광고 신고'">
          <h2>광고 신고</h2>
          <p>신고하는 이유를 선택해 주세요. 신고한 사람은 광고주에게 알려지지 않아요.</p>
          <button v-for="[code, label] in REPORT_REASONS" :key="code" :disabled="busy" @click="report(code)">{{ label }}</button>
          <button class="secondary" @click="menu = ''">닫기</button>
        </template>
        <template v-else>
          <div class="row head"><h2>이 광고가 보이는 이유</h2><button aria-label="닫기" @click="menu = ''"><UserIcon name="close" /></button></div>
          <div class="row payer"><UserAvatar :handle="landing.handle" :src="landing.avatar_url || ''" /><span><b>{{ landing.handle }}</b><span class="muted">이 광고를 낸 계정</span></span></div>
          <p v-if="reason" class="reason"><b v-if="reason.tag">#{{ reason.tag }}에 관심이 있는 분께 보여 주는 광고예요</b>{{ reason.message }}</p>
          <span v-else-if="busy" class="skeleton reason-wait loading" role="status" aria-label="이유를 불러오는 중"></span>
          <p class="note">회원님의 메시지, 검색 기록, 나이, 위치는 쓰지 않았어요.</p>
          <div class="pair">
            <button class="secondary" :disabled="busy" @click="hide">광고 숨기기</button>
            <button class="secondary" @click="open('광고 신고')">광고 신고</button>
          </div>
        </template>
        <p v-if="error" role="alert">{{ error }}</p>
      </section>
    </div>
  </article>
</template>
<style scoped>
.reason-wait { height: 44px; }
article { display: flex; flex-direction: column; gap: 8px; padding-bottom: 12px; border-bottom: 1px solid var(--line); }
/* 이름 바로 아래에 광고 표시를 두고, 프로필 사진과 옵션은 두 줄 높이를 쓴다. */
.author { --size: 34px; position: relative; min-height: 44px; align-items: flex-start; }
.author a.row { gap: 10px; }
.author a.row b { padding-bottom: 18px; }
.label { position: absolute; left: 44px; bottom: 0; min-width: 0; min-height: 24px; padding: 0; color: var(--muted); font-size: 12px; }
.more { margin-left: auto; }
.visual { overflow: hidden; border-radius: 16px; }
.visual > a { display: block; }
.visual .visit { display: flex; align-items: center; justify-content: space-between; min-height: 48px; padding: 0 16px; background: #0757db; color: white; font-weight: 700; }
.visit span { font-size: 22px; line-height: 1; }
/* 숫자는 게시물처럼 아이콘 바로 옆에 붙인다. */
.actions .row { gap: 4px; margin-inline: -8px; }
.num { margin: 0 10px 0 -8px; font-size: 14px; font-weight: 700; }
.talk { display: inline-flex; align-items: center; }
.talk svg { margin-inline: 8px; }
.talk .num { margin: 0 10px 0 0; }
.actions button:last-child { margin-left: auto; }
.actions button:first-child[aria-pressed=true] { color: var(--like); }
.actions [aria-pressed=true] svg { fill: currentColor; }
.actions .burst svg { animation: like-pop .3s var(--ease-out); }
@keyframes like-pop { 40% { transform: scale(1.25); } }
@media (prefers-reduced-motion: reduce) { .actions .burst svg { animation: none; } }
.copy { font-size: 15px; line-height: 1.6; white-space: pre-wrap; overflow-wrap: anywhere; }
.by { margin-right: 6px; font-weight: 700; }
.dialog { text-align: center; }
.dialog:focus { outline: none; }
.dialog button { min-height: 36px; }
.dialog.options { width: min(400px, 100%); padding: 0; gap: 0; }
.dialog.options > * { display: grid; place-items: center; min-height: 48px; border-radius: 0; background: white; }
.options > * + * { border-top: 1px solid var(--line); }
.options .danger { font-weight: 700; }
.dialog.why { width: min(480px, 100%); text-align: left; }
.head { justify-content: space-between; }
.payer { --size: 44px; }
.payer > span:last-child, .reason { display: grid; }
.payer .muted, .reason { font-size: 14px; }
.reason { padding-top: 16px; border-top: 1px solid var(--line); }
.note { padding: 14px 16px; border-radius: 10px; background: #f5f9ff; }
.pair { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.pair button { min-height: 44px; }
</style>

<script setup>
import { computed, ref } from 'vue'
import { people, posts, otherName } from '../../api/user'
import { useEscape } from '../../composables/escape'
import { useInfiniteScroll } from '../../composables/infinite'
import { useKeepPlace } from '../../composables/place'
import { session } from '../../stores/session'
import { cameBack } from '../../stores/postOrigin'
import { recall, rememberFeed } from '../feed/list'
import AvatarViewer from '../../components/common/AvatarViewer.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'
import UserIcon from '../../components/common/UserIcon.vue'
import PostMedia from '../../components/common/PostMedia.vue'
import ProfileSkeleton from './ProfileSkeleton.vue'

const props = defineProps({ handle: { type: String, required: true } })
const user = ref(null)
const missing = ref(false)
const mine = computed(() => props.handle === session.user.handle)
const saved = ref(false)
const list = ref([])
const cursor = ref(null)
const panel = ref('')
const zoomed = ref(false)
const accounts = ref([])
const error = ref('')
const loading = ref(false)

async function loadProfile() {
  try {
    user.value = await people.profile(props.handle)
  } catch {
    missing.value = true
  }
}
// 탭을 바꾼 뒤 늦게 도착한 이전 탭의 응답은 버린다.
let ticket = 0
const failed = ref(false)
async function loadPosts(more = false) {
  const current = ++ticket
  loading.value = true
  error.value = ''
  failed.value = false
  try {
    const next = more ? cursor.value : undefined
    const page = saved.value ? await posts.bookmarks(next) : await posts.byUser(props.handle, next)
    if (current !== ticket) return
    list.value = more ? [...list.value, ...page.items] : page.items
    cursor.value = page.next_cursor
  } catch (err) {
    if (current === ticket) {
      error.value = err.message
      failed.value = true
    }
  } finally {
    if (current === ticket) loading.value = false
  }
}
const { sentinel } = useInfiniteScroll(() => {
  if (!loading.value && cursor.value && !error.value) loadPosts(true)
}, loading)
function show(savedTab) {
  if (saved.value !== savedTab) {
    list.value = []
    cursor.value = null
  }
  saved.value = savedTab
  loadPosts()
}
async function follow() {
  const on = !user.value.followed_by_me
  try {
    await people.follow(props.handle, on)
    user.value.followed_by_me = on
    user.value.follower_count += on ? 1 : -1
  } catch (err) {
    error.value = err.message
  }
}
async function block(on) {
  try {
    await people.block(props.handle, on)
    panel.value = ''
    await loadProfile()
    await loadPosts()
  } catch (err) {
    error.value = err.message
  }
}
async function openList(kind) {
  panel.value = kind
  accounts.value = []
  try {
    const page = kind === '팔로워' ? await people.followers(props.handle) : await people.following(props.handle)
    accounts.value = page.items
  } catch (err) {
    error.value = err.message
  }
}
useEscape(() => { panel.value = '' })

const owner = session.user.handle
const keepKey = 'profile/' + props.handle
const kept = cameBack() ? recall(keepKey, owner) : null
useKeepPlace(kept, top => {
  if (!user.value || !list.value.length) return
  rememberFeed(keepKey, { user: user.value, saved: saved.value, list: list.value, cursor: cursor.value, top, owner })
})
if (kept) {
  user.value = kept.user
  saved.value = kept.saved
  list.value = kept.list
  cursor.value = kept.cursor
} else {
  loadPosts()
}
// 게시물 수 등은 그사이 바뀌었을 수 있어 되살린 화면에서도 다시 읽는다.
loadProfile()
</script>

<template>
  <section v-if="user" class="profile">
    <header>
      <component :is="user.avatar_url ? 'button' : 'div'" class="portrait" :aria-label="user.avatar_url ? handle + '님의 프로필 사진 크게 보기' : undefined" @click="zoomed = !!user.avatar_url">
        <UserAvatar :handle="handle" :name="user.nickname" :src="user.avatar_url || ''" />
      </component>
      <div class="stack">
        <div class="row">
          <h1>{{ handle }}</h1>
          <button v-if="!mine && !user.blocked_by_me" aria-label="프로필 옵션" @click="panel = '계정 차단'">•••</button>
        </div>
        <div class="row counts">
          <span>게시물 <b>{{ user.post_count }}</b></span>
          <button @click="openList('팔로워')">팔로워 <b>{{ user.follower_count }}</b></button>
          <button @click="openList('팔로우')">팔로우 <b>{{ user.following_count }}</b></button>
        </div>
        <p v-if="otherName(user) || user.bio"><b v-if="otherName(user)">{{ otherName(user) }}</b><br v-if="otherName(user) && user.bio">{{ user.bio }}</p>
      </div>
      <div class="actions">
        <template v-if="mine">
          <a class="secondary" href="#/settings/profile">프로필 편집</a>
          <a class="secondary" href="#/settings">설정</a>
        </template>
        <button v-else-if="user.blocked_by_me" class="secondary" @click="block(false)">차단 해제</button>
        <template v-else>
          <button :class="user.followed_by_me ? 'secondary' : 'primary'" @click="follow">{{ user.followed_by_me ? '팔로잉' : '팔로우' }}</button>
          <a class="secondary" :href="'#/messages/' + handle">메시지</a>
        </template>
      </div>
    </header>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="filters">
      <button :aria-pressed="!saved" @click="show(false)"><UserIcon name="grid" />게시물</button>
      <button v-if="mine" :aria-pressed="saved" @click="show(true)"><UserIcon name="saved" />저장됨</button>
    </div>
    <div v-if="loading && !list.length" class="tiles loading" role="status" aria-label="게시물을 불러오는 중"><i v-for="n in 9" :key="n" class="tile skeleton"></i></div>
    <div v-else class="tiles">
      <a v-for="item in list" :key="item.id" :href="'#/post/' + item.id" :aria-label="item.title">
        <PostMedia :post="item" thumbnail />
        <span><UserIcon name="heart" />{{ item.like_count }} <UserIcon name="comment" />{{ item.comment_count }}</span>
      </a>
    </div>
<div v-if="cursor" ref="sentinel" class="sentinel" aria-live="polite">
      <button v-if="error" class="secondary" @click="error = ''; loadPosts(true)">다시 시도</button>
      <span v-else-if="loading" class="spinner" role="status" aria-label="불러오는 중"></span>
    </div>
    <p v-if="failed && !list.length" class="empty"><button class="secondary" @click="loadPosts()">다시 시도</button></p>
    <div v-if="!list.length && !loading && !failed" class="nothing">
      <i><UserIcon :name="user.blocked_by_me ? 'block' : saved ? 'saved' : 'photo'" /></i>
      <h2>{{ user.blocked_by_me ? '차단한 계정이에요' : saved ? '저장한 게시물이 없어요' : '아직 게시물이 없어요' }}</h2>
      <p v-if="user.blocked_by_me">차단한 계정의 게시물은 보이지 않아요.</p>
      <p v-else-if="saved">마음에 드는 게시물을 저장하면 여기에 모여요.</p>
      <template v-else-if="mine"><p>게시물을 올리면 회원님의 프로필에 표시돼요.</p><a class="blue" href="#/create">첫 게시물 만들기</a></template>
    </div>
    <AvatarViewer v-if="zoomed" :handle="handle" :src="user.avatar_url" :detail="user.avatar_detail_url || ''" @close="zoomed = false" />
    <div v-if="panel" class="shade" @click.self="panel = ''">
      <section class="dialog" role="dialog" :aria-label="panel">
        <h2>{{ panel }}</h2>
        <template v-if="panel === '계정 차단'">
          <p>{{ handle }}님과 서로 팔로우가 해제되고 글과 프로필이 보이지 않아요.</p>
          <button class="danger" @click="block(true)">차단하기</button>
        </template>
        <template v-else>
          <a v-for="item in accounts" :key="item.handle" class="row" :href="'#/profile/' + item.handle" @click="panel = ''">
            <UserAvatar :handle="item.handle" :name="item.nickname" :src="item.avatar_url || ''" />
            <span><b>{{ item.handle }}</b><template v-if="otherName(item)"><br><small>{{ otherName(item) }}</small></template></span>
          </a>
          <p v-if="!accounts.length">표시할 계정이 없어요.</p>
        </template>
        <button class="secondary" @click="panel = ''">닫기</button>
      </section>
    </div>
  </section>
  <p v-else-if="missing" class="empty">프로필을 찾을 수 없어요.</p>
  <section v-else class="profile loading" role="status" aria-label="프로필을 불러오는 중">
    <ProfileSkeleton />
    <div class="filters wait"></div>
    <div class="tiles"><i v-for="n in 9" :key="n" class="tile skeleton"></i></div>
  </section>
</template>
<style scoped>
.profile { max-width: 935px; margin: 12px auto 0; }
header { display: grid; grid-template-columns: 150px 1fr; align-items: center; gap: 24px 40px; max-width: 640px; margin-inline: auto; padding: 16px 16px 36px; }
.portrait { --size: 150px; font-size: 56px; justify-self: center; border-radius: 50%; }
.stack { gap: 18px; }
.row { flex-wrap: wrap; }
h1 { font-size: 20px; font-weight: 400; margin-right: 12px; }
.counts { gap: 40px; font-size: 16px; }
header p { white-space: pre-line; }
.actions { grid-column: 1 / -1; display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0,1fr); gap: 8px; }
.filters { display: flex; justify-content: center; border-bottom: 1px solid var(--line); margin-bottom: 4px; }
.filters button { display: flex; align-items: center; justify-content: center; gap: 8px; width: min(160px, 50%); height: 52px; margin-bottom: -1px; border-bottom: 2px solid transparent; color: var(--muted); font-size: 13px; font-weight: 700; }
.filters svg { width: 20px; }
.filters [aria-pressed=true] { border-bottom-color: black; color: black; }
.nothing { display: grid; justify-items: center; gap: 10px; padding: 56px 24px; text-align: center; }
.nothing i { display: grid; place-items: center; width: 72px; height: 72px; margin-bottom: 6px; border: 2px solid; border-radius: 50%; }
.nothing svg { width: 34px; height: 34px; stroke-width: 1.5; }
.nothing h2 { font-size: 22px; }
.nothing p { color: var(--muted); }
.tiles { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 4px; }
.tiles a[aria-label] { display: block; position: relative; opacity: 1; aspect-ratio: 1; }
.tile { aspect-ratio: 1; border-radius: 0; }
.wait { height: 52px; }
.tiles span { display: none; position: absolute; inset: 0; align-items: center; justify-content: center; gap: 6px; background: #0006; color: white; font-weight: 700; }
.tiles a:is(:hover,:focus-visible) span { display: flex; }
@media(max-width:720px) {
  header { grid-template-columns: 76px 1fr; align-items: start; gap: 16px 12px; padding: 0 0 20px; }
  .portrait { --size: 72px; font-size: 26px; }
  .counts { gap: 10px; font-size: 13px; }
  .stack { gap: 12px; }
}
</style>

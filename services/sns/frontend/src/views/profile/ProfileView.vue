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
import LoadFailed from '../../components/common/LoadFailed.vue'
import LinkedText from '../../components/common/LinkedText.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'
import UserIcon from '../../components/common/UserIcon.vue'
import PostMedia from '../../components/common/PostMedia.vue'
import ProfileSkeleton from './ProfileSkeleton.vue'

const props = defineProps({ handle: { type: String, required: true } })
const user = ref(null)
const missing = ref(false)
const unreachable = ref(false)
const mine = computed(() => props.handle === session.user.handle)
// posts(게시물), reposts(리포스트), saved(저장됨). 저장됨은 나만 본다.
const tab = ref('posts')
const list = ref([])
// 글을 열어 저장이나 리포스트를 취소하고 돌아오면 내 탭에서 바로 뺀다.
const shown = computed(() => {
  const kept = mine.value && { reposts: 'reposted_by_me', saved: 'bookmarked_by_me' }[tab.value]
  return kept ? list.value.filter(item => item[kept]) : list.value
})
const cursor = ref(null)
const panel = ref('')
const zoomed = ref(false)
const accounts = ref([])
const error = ref('')
const loading = ref(false)

async function loadProfile() {
  unreachable.value = false
  try {
    user.value = await people.profile(props.handle)
  } catch (err) {
    if (!err.status || err.status >= 500) unreachable.value = true
    else missing.value = true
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
    const page = tab.value === 'saved' ? await posts.bookmarks(next)
      : tab.value === 'reposts' ? await posts.repostsBy(props.handle, next)
        : await posts.byUser(props.handle, next)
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
function show(next) {
  if (tab.value !== next) {
    list.value = []
    cursor.value = null
  }
  tab.value = next
  loadPosts()
}
function retry() {
  loadProfile()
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
  rememberFeed(keepKey, { user: user.value, tab: tab.value, list: list.value, cursor: cursor.value, top, owner })
})
if (kept) {
  user.value = kept.user
  tab.value = kept.tab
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
      <div class="about">
        <div class="row name">
          <h1>{{ handle }}</h1>
          <a v-if="mine" href="#/settings" aria-label="설정"><UserIcon name="settings" /></a>
          <button v-else-if="!user.blocked_by_me" aria-label="프로필 옵션" @click="panel = '계정 차단'">•••</button>
        </div>
        <p v-if="otherName(user)">{{ otherName(user) }}</p>
        <div class="row counts">
          <span>게시물 <b>{{ user.post_count }}</b></span>
          <button @click="openList('팔로워')">팔로워 <b>{{ user.follower_count }}</b></button>
          <button @click="openList('팔로우')">팔로우 <b>{{ user.following_count }}</b></button>
        </div>
        <p v-if="user.bio" class="bio"><LinkedText :text="user.bio" /></p>
      </div>
      <div class="row buttons">
        <a v-if="mine" class="secondary" href="#/settings/profile">프로필 편집</a>
        <button v-else-if="user.blocked_by_me" class="secondary" @click="block(false)">차단 해제</button>
        <template v-else>
          <button :class="user.followed_by_me ? 'secondary' : 'primary'" @click="follow">{{ user.followed_by_me ? '팔로잉' : '팔로우' }}</button>
          <a class="secondary" :href="'#/messages/' + handle">메시지</a>
        </template>
      </div>
    </header>
    <p v-if="error && !failed" role="alert">{{ error }}</p>
    <div class="filters">
      <button :aria-pressed="tab === 'posts'" aria-label="게시물" title="게시물" @click="show('posts')"><UserIcon name="grid" /></button>
      <button :aria-pressed="tab === 'reposts'" aria-label="리포스트" title="리포스트" @click="show('reposts')"><UserIcon name="repost" /></button>
      <button v-if="mine" :aria-pressed="tab === 'saved'" aria-label="저장됨" title="저장됨" @click="show('saved')"><UserIcon name="saved" /></button>
    </div>
    <div v-if="loading && !list.length" class="tiles loading" role="status" aria-label="게시물을 불러오는 중"><i v-for="n in 9" :key="n" class="tile skeleton"></i></div>
    <div v-else class="tiles">
      <a v-for="item in shown" :key="item.id" :href="'#/post/' + item.id" :aria-label="item.title">
        <PostMedia :post="item" thumbnail />
        <span><UserIcon name="heart" />{{ item.like_count }} <UserIcon name="comment" />{{ item.comment_count }}</span>
      </a>
    </div>
<div v-if="cursor" ref="sentinel" class="sentinel" aria-live="polite">
      <button v-if="error" class="secondary" @click="error = ''; loadPosts(true)">다시 시도</button>
      <span v-else-if="loading" class="spinner" role="status" aria-label="불러오는 중"></span>
    </div>
    <LoadFailed v-if="failed && !list.length" what="게시물을" :detail="error" @retry="loadPosts()" />
    <div v-if="!shown.length && !loading && !cursor && !failed" class="nothing">
      <i><UserIcon :name="user.blocked_by_me ? 'block' : tab === 'saved' ? 'saved' : tab === 'reposts' ? 'repost' : 'photo'" /></i>
      <template v-if="mine && tab === 'posts'">
        <h2>사진 공유</h2>
        <p>사진을 공유하면 회원님의 프로필에 표시돼요.</p>
        <a class="blue" href="#/create">첫 게시물 만들기</a>
      </template>
      <p v-else>{{ user.blocked_by_me ? '차단한 계정의 게시물은 보이지 않아요.' : tab === 'saved' ? '저장한 게시물이 없어요.' : tab === 'reposts' ? '아직 리포스트한 게시물이 없어요.' : '아직 게시물이 없어요.' }}</p>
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
  <LoadFailed v-else-if="unreachable" what="프로필을" @retry="retry" />
  <section v-else class="profile loading" role="status" aria-label="프로필을 불러오는 중">
    <ProfileSkeleton />
    <div class="filters wait"></div>
    <div class="tiles"><i v-for="n in 9" :key="n" class="tile skeleton"></i></div>
  </section>
</template>
<style scoped>
.profile { max-width: 935px; margin: 12px auto 0; }
header { display: grid; grid-template-columns: 150px 1fr; align-items: center; gap: 24px 32px; width: min(100%, 600px); margin: 0 auto; padding: 16px 0 40px; }
.portrait { --size: 150px; border-radius: 50%; }
.about { display: grid; gap: 6px; min-width: 0; font-size: 15px; }
.name { gap: 4px; min-height: 40px; }
h1 { min-width: 0; font-size: 22px; }
.counts { flex-wrap: wrap; gap: 4px 18px; }
.bio { margin-top: 8px; white-space: pre-line; }
.buttons { grid-column: 1 / -1; gap: 8px; }
.buttons > * { flex: 1; min-height: 44px; border-radius: 22px; font-size: 15px; }
.filters { display: flex; justify-content: center; margin-bottom: 4px; border-bottom: 1px solid var(--line); }
.filters button { position: relative; width: min(33%, 300px); height: 52px; color: #8e8e8e; }
.filters [aria-pressed=true] { color: black; }
.filters [aria-pressed=true]::after { content: ''; position: absolute; bottom: -1px; left: 50%; width: 72px; height: 2px; background: black; transform: translateX(-50%); }
.nothing { display: grid; justify-items: center; gap: 12px; padding: 64px 16px; text-align: center; }
.nothing i { display: grid; place-items: center; width: 72px; height: 72px; border-radius: 50%; background: #f3f5f7; }
.nothing svg { width: 32px; height: 32px; stroke-width: 1.5; }
.nothing h2 { font-size: 24px; }
.tiles { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 4px; }
.tiles a[aria-label] { display: block; position: relative; opacity: 1; aspect-ratio: 1; }
.tile { aspect-ratio: 1; border-radius: 0; }
.wait { height: 52px; }
.tiles span { display: none; position: absolute; inset: 0; align-items: center; justify-content: center; gap: 6px; background: #0006; color: white; font-weight: 700; }
.tiles a:is(:hover,:focus-visible) span { display: flex; }
@media(max-width:720px) {
  header { grid-template-columns: 88px 1fr; gap: 16px; padding: 4px 0 20px; }
  .portrait { --size: 88px; }
  .about { gap: 4px; font-size: 14px; }
  h1 { font-size: 20px; }
  .counts { gap: 4px 12px; }
}
/* 차단하기는 게시물의 삭제 확인과 같은 빨간 버튼이다. */
.dialog > .danger { min-height: 44px; border-radius: 22px; background: #b42332; color: white; font-weight: 700; }
.counts button { min-height: 32px; }
</style>

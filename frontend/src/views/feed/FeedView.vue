<script setup>
import { computed, onUnmounted, ref } from 'vue'
import { posts, discovery } from '../../api/user'
import { session, search, refreshCounts } from '../../stores/session'
import UserAvatar from '../../components/common/UserAvatar.vue'
import PostCard from '../../components/common/PostCard.vue'
import PostMedia from '../../components/common/PostMedia.vue'

const props = defineProps({ page: { type: String, required: true }, param: { type: String, default: '' } })
defineEmits(['logout'])
const TABS = { 최신: 'latest', 팔로잉: 'following' }
const SCOPES = { 전체: 'all', 게시글: 'posts', 사용자: 'users', 해시태그: 'tags' }
const tab = ref('최신')
const scope = ref('전체')
const query = ref(props.param)
const panel = ref('')
const list = ref([])
const cursor = ref(null)
const loading = ref(false)
const error = ref('')
const fresh = ref(0)
const result = ref(null)
const trending = ref([])
const alerts = ref([])
const isTag = props.param.startsWith('#')

async function load(more = false) {
  loading.value = true
  error.value = ''
  try {
    const next = more ? cursor.value : undefined
    const page = props.page === 'search' && isTag
      ? await posts.byTag(props.param.slice(1), next)
      : await posts.feed(TABS[tab.value], next)
    list.value = more ? [...list.value, ...page.items] : page.items
    cursor.value = page.next_cursor
    fresh.value = 0
  } catch (err) {
    error.value = err.message
  } finally {
    loading.value = false
  }
}
async function runSearch() {
  loading.value = true
  error.value = ''
  try {
    result.value = await discovery.search(props.param, SCOPES[scope.value])
  } catch (err) {
    error.value = err.message
  } finally {
    loading.value = false
  }
}
function switchTab(label) {
  tab.value = label
  load()
}
function switchScope(label) {
  scope.value = label
  runSearch()
}
async function checkNew() {
  if (!list.value.length) return
  try {
    fresh.value = (await posts.newCount(TABS[tab.value], list.value[0].id)).count
  } catch {
    // 배너 숫자는 실패해도 화면을 막지 않는다.
  }
}
async function openAlerts() {
  panel.value = '알림'
  try {
    alerts.value = (await discovery.notifications()).items
    if (alerts.value.some(item => !item.read)) {
      await discovery.readNotifications({ all: true })
      refreshCounts()
    }
  } catch (err) {
    alerts.value = []
    error.value = err.message
  }
}
function removed(id) {
  list.value = list.value.filter(item => item.id !== id)
}

const single = ref(null)
if (props.page === 'post') {
  posts.get(props.param).then(post => { single.value = post }).catch(err => { error.value = err.message })
} else if (props.page === 'search') {
  if (isTag) load()
  else runSearch()
} else {
  load()
  discovery.trendingTags().then(data => { trending.value = data.items }).catch(() => {})
}
const timer = props.page === 'home' ? setInterval(checkNew, 30000) : null
onUnmounted(() => clearInterval(timer))

const sections = computed(() => result.value?.sections || null)
const resultCount = computed(() => {
  if (isTag) return list.value.length
  const counts = result.value?.counts || {}
  const key = SCOPES[scope.value]
  return key === 'all' ? (counts.posts || 0) + (counts.users || 0) + (counts.tags || 0) : counts[key] || 0
})
const foundUsers = computed(() => sections.value?.users || (scope.value === '사용자' ? result.value?.items || [] : []))
const foundTags = computed(() => sections.value?.tags || (scope.value === '해시태그' ? result.value?.items || [] : []))
const foundPosts = computed(() => isTag ? list.value
  : sections.value?.posts || (scope.value === '게시글' ? result.value?.items || [] : []))
const suggestedTags = computed(() => result.value?.suggestions?.tags || trending.value.map(item => item.name))

const ALERT_TEXT = {
  like: '게시글을 좋아합니다.', comment: '게시글에 댓글을 남겼습니다.', follow: '회원님을 팔로우합니다.',
  invite: '그룹 대화에 초대했습니다.', moderation: '운영 조치 안내가 있습니다.',
}
function alertLink(item) {
  if (item.target_type === 'post') return '#/post/' + item.target_id
  if (item.target_type === 'room') return '#/messages'
  if (item.target_type === 'action') return '#/safety'
  return item.actor ? '#/profile/' + item.actor.handle : '#/home'
}
function alertText(item) {
  const who = item.actor ? item.actor.handle + '님' : '누군가'
  const others = item.group_count > 1 ? ` 외 ${item.group_count - 1}명이` : '이'
  return who + others + ' ' + ALERT_TEXT[item.type]
}
</script>
<template>
  <div v-if="page === 'post'" class="shade">
    <div class="single">
      <a href="#/home" aria-label="닫기">×</a>
      <PostCard v-if="single" :post="single" detail />
      <p v-else-if="error" class="empty">{{ error }}</p>
      <p v-else class="empty muted">불러오는 중…</p>
    </div>
  </div>
  <section v-else-if="page === 'search'" class="center stack results">
    <form class="row" @submit.prevent="search(query)">
      <input v-model.trim="query" type="search" aria-label="검색어" placeholder="검색" maxlength="50" required>
      <button class="primary">검색</button>
    </form>
    <h1>{{ param }}</h1>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-else class="muted">{{ loading ? '찾는 중…' : '검색 결과 ' + resultCount + '건' }}</p>
    <div v-if="!isTag" class="tabs">
      <button v-for="(_, label) in SCOPES" :key="label" :aria-pressed="scope === label" @click="switchScope(label)">{{ label }}</button>
    </div>
    <template v-if="foundUsers.length">
      <h2>사용자</h2>
      <a v-for="user in foundUsers" :key="user.handle" :href="'#/profile/' + user.handle" class="row"><UserAvatar :handle="user.handle" :name="user.nickname" />{{ user.handle }} · {{ user.nickname }}</a>
    </template>
    <template v-if="foundTags.length">
      <h2>해시태그</h2>
      <button v-for="tag in foundTags" :key="tag.name" class="row" @click="search('#' + tag.name)">#{{ tag.name }} · 게시물 {{ tag.post_count }}</button>
    </template>
    <template v-if="foundPosts.length">
      <h2>게시글</h2>
      <div class="grid"><a v-for="item in foundPosts" :key="item.id" :href="'#/post/' + item.id"><PostMedia :post="item" thumbnail /></a></div>
      <button v-if="isTag && cursor" class="secondary" :disabled="loading" @click="load(true)">더 보기</button>
    </template>
    <div v-if="!loading && !error && !resultCount" class="empty stack">
      <h2>‘{{ param }}’ 검색 결과가 없어요</h2>
      <p>검색어의 철자를 확인하거나 비슷한 태그로 검색해 보세요.</p>
      <div v-if="suggestedTags.length" class="suggest"><b>비슷한 공개 태그</b>
        <button v-for="tag in suggestedTags.slice(0, 3)" :key="tag" class="secondary" @click="search('#' + tag)">#{{ tag }}</button>
      </div>
      <div class="suggest"><b>이 주제로 첫 글 쓰기</b><a class="primary" :href="'#/create/' + encodeURIComponent(param.replace(/^#/, ''))">글쓰기</a></div>
    </div>
  </section>
  <div v-else class="home-layout">
    <section class="stack">
      <div class="tabs">
        <button v-for="(_, label) in TABS" :key="label" :aria-pressed="tab === label" @click="switchTab(label)">{{ label }}</button>
        <button class="mobile" @click="openAlerts">알림{{ session.unreadAlerts ? ' ' + session.unreadAlerts : '' }}</button>
      </div>
      <button v-if="fresh" class="primary banner" @click="load()">↑ 새 게시물 {{ fresh }}{{ fresh >= 99 ? '+' : '' }}개</button>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="loading && !list.length" class="empty muted">불러오는 중…</p>
      <div v-else-if="!list.length && tab === '팔로잉' && !error" class="empty stack">
        <h2>팔로우한 사람의 게시물이 없어요</h2>
        <button class="blue" @click="switchTab('최신')">최신 글 둘러보기</button>
      </div>
      <div v-else-if="!list.length && !error" class="empty stack">
        <h2>아직 게시물이 없어요</h2>
        <a class="blue" href="#/create">첫 게시물 만들기</a>
      </div>
      <PostCard v-for="item in list" :key="item.id" :post="item" @removed="removed" />
      <button v-if="cursor" class="secondary" :disabled="loading" @click="load(true)">{{ loading ? '불러오는 중…' : '더 보기' }}</button>
    </section>
    <aside class="stack">
      <div class="row">
        <UserAvatar :handle="session.user.handle" :name="session.user.nickname" />
        <a class="grow" href="#/profile"><b>{{ session.user.handle }}</b><br><span class="muted">{{ session.user.nickname }}</span></a>
        <button @click="openAlerts">알림<b v-if="session.unreadAlerts" class="badge">{{ session.unreadAlerts }}</b></button>
        <button class="blue" @click="$emit('logout')">로그아웃</button>
      </div>
      <b class="muted">지금 많이 쓰는 태그</b>
      <p v-if="!trending.length" class="muted">아직 집계된 태그가 없어요.</p>
      <button v-for="(tag, i) in trending.slice(0, 5)" :key="tag.name" class="row" @click="search('#' + tag.name)">{{ i + 1 }} <b class="grow">#{{ tag.name }}</b><small>24시간 {{ tag.post_count_24h }}개</small></button>
      <small>© 2026 tmi</small>
    </aside>
    <div v-if="panel" class="shade" @click.self="panel = ''">
      <div class="dialog">
        <h2>{{ panel }}</h2>
        <p v-if="!alerts.length">새 알림이 없어요.</p>
        <a v-for="item in alerts" :key="item.id" :href="alertLink(item)" :class="{ unread: !item.read }" @click="panel = ''">{{ alertText(item) }}</a>
        <button @click="panel = ''">닫기</button>
      </div>
    </div>
  </div>
</template>
<style scoped>
.home-layout { display: grid; grid-template-columns: minmax(0,470px) 319px; gap: 64px; justify-content: center; }
aside { padding-top: 22px; --size: 44px; }
aside button { font-size: 12px; text-align: left; }
aside > b { margin-top: 20px; }
.banner { justify-self: center; border-radius: 24px; }
.grid { display: grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap: 4px; }
.results { width: min(935px,100%); margin: 6px auto; }
.results form { max-width: 474px; }
.results input { border-radius: 8px; border: 0; background: #efefef; }
.results .empty { width: min(650px,100%); margin: auto; }
.suggest { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; border-top: 1px solid var(--line); padding: 16px 0; }
.suggest b { margin-right: auto; }
.single { width: min(1180px, 94vw); max-height: 94dvh; overflow: auto; background: white; border-radius: 8px; }
.single > a { position: fixed; top: 12px; right: 12px; color: white; font-size: 30px; }
.mobile { display: none; }
.unread { font-weight: 700; }
aside .badge { margin-left: 4px; }
@media(max-width: 995px) {
  .home-layout { grid-template-columns: minmax(0,470px); }
  aside { display: none; }
  .mobile { display: block; margin-left: auto; }
}
</style>

<script setup>
import { computed, onUnmounted, ref } from 'vue'
import { posts, discovery, otherName } from '../../api/user'
import { session, search } from '../../stores/session'
import { useEscape } from '../../composables/escape'
import { useInfiniteScroll } from '../../composables/infinite'
import UserIcon from '../../components/common/UserIcon.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'
import PostCard from '../../components/common/PostCard.vue'
import PostSkeleton from '../../components/common/PostSkeleton.vue'
import PostMedia from '../../components/common/PostMedia.vue'
import SearchBar from '../search/SearchBar.vue'

const props = defineProps({ page: { type: String, required: true }, param: { type: String, default: '' } })
defineEmits(['logout'])
const TABS = { 최신: 'latest', 팔로잉: 'following' }
const SCOPES = { 전체: 'all', 게시글: 'posts', 사용자: 'users', 해시태그: 'tags' }
const tab = ref('최신')
const scope = ref('전체')
const list = ref([])
const cursor = ref(null)
const loading = ref(false)
const error = ref('')
const fresh = ref(0)
const result = ref(null)
const trending = ref([])
const isTag = props.param.startsWith('#')

async function load(more = false) {
  const asked = tab.value
  loading.value = true
  error.value = ''
  try {
    const next = more ? cursor.value : undefined
    const page = props.page === 'search' && isTag
      ? await posts.byTag(props.param.slice(1), next)
      : await posts.feed(props.page === 'explore' ? 'latest' : TABS[tab.value], next)
    // 기다리는 동안 다른 탭으로 옮겼으면 늦게 온 응답은 버린다.
    if (asked !== tab.value) return
    list.value = more ? [...list.value, ...page.items] : page.items
    cursor.value = page.next_cursor
    fresh.value = 0
  } catch (err) {
    if (asked === tab.value) error.value = err.message
  } finally {
    if (asked === tab.value) loading.value = false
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
  list.value = []
  cursor.value = null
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
// 피드·탐색·태그 목록은 끝까지 스크롤하면 다음 쪽을 자동으로 불러온다.
function more() {
  if (!loading.value && cursor.value && !error.value) load(true)
}
const { sentinel } = useInfiniteScroll(more, loading)
function removed(id) {
  list.value = list.value.filter(item => item.id !== id)
}

const single = ref(null)
if (props.page === 'post') {
  posts.get(props.param).then(post => { single.value = post }).catch(err => { error.value = err.message })
} else if (props.page === 'search') {
  if (isTag) load()
  else runSearch()
} else if (props.page === 'explore') {
  load()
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

// 게시물 상세는 모달이라 Esc로 닫는다.
useEscape(() => { if (props.page === 'post') location.hash = '/home' })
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
  <section v-else-if="page === 'explore'" class="explore">
    <h1 class="sr-only">탐색</h1>
    <SearchBar autofocus />
    <p v-if="error && !list.length" class="empty">게시물을 불러오지 못했어요. <button class="blue" @click="load()">다시 시도</button></p>
    <div v-else-if="loading && !list.length" class="grid loading" role="status" aria-label="게시물을 불러오는 중"><span v-for="n in 15" :key="n" class="tile skeleton"></span></div>
    <p v-else-if="!list.length" class="empty">아직 둘러볼 게시물이 없어요.</p>
    <div v-else class="grid">
      <a v-for="item in list" :key="item.id" class="tile" :href="'#/post/' + item.id" :aria-label="item.title">
        <PostMedia :post="item" thumbnail />
        <span><UserIcon name="heart" />{{ item.like_count }} <UserIcon name="comment" />{{ item.comment_count }}</span>
      </a>
    </div>
<div v-if="cursor" ref="sentinel" class="sentinel" aria-live="polite">
      <button v-if="error" class="secondary" @click="error = ''; load(true)">다시 시도</button>
      <span v-else-if="loading" class="spinner" role="status" aria-label="불러오는 중"></span>
    </div>
  </section>
  <section v-else-if="page === 'search'" class="explore stack results">
    <SearchBar :value="param" />
    <h1>{{ param }}</h1>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-else class="muted">{{ loading ? '찾는 중…' : '검색 결과 ' + resultCount + '건' }}</p>
    <div v-if="!isTag" class="tabs">
      <button v-for="(_, label) in SCOPES" :key="label" :aria-pressed="scope === label" @click="switchScope(label)">{{ label }}</button>
    </div>
    <template v-if="foundUsers.length">
      <h2>사용자</h2>
      <a v-for="user in foundUsers" :key="user.handle" :href="'#/profile/' + user.handle" class="row"><UserAvatar :handle="user.handle" :name="user.nickname" :src="user.avatar_url || ''" /><span><b>{{ user.handle }}</b><template v-if="otherName(user)"><br><small>{{ otherName(user) }}</small></template></span></a>
    </template>
    <template v-if="foundTags.length">
      <h2>해시태그</h2>
      <button v-for="tag in foundTags" :key="tag.name" class="row" @click="search('#' + tag.name)">#{{ tag.name }} · 게시물 {{ tag.post_count }}</button>
    </template>
    <template v-if="foundPosts.length">
      <h2>게시글</h2>
      <div class="grid">
        <a v-for="item in foundPosts" :key="item.id" class="tile" :href="'#/post/' + item.id" :aria-label="item.title">
          <PostMedia :post="item" thumbnail />
          <span><UserIcon name="heart" />{{ item.like_count }} <UserIcon name="comment" />{{ item.comment_count }}</span>
        </a>
      </div>
      <button v-if="scope === '전체' && !isTag && (result?.counts?.posts || 0) > foundPosts.length" class="secondary" @click="switchScope('게시글')">게시글 더 보기</button>
<div v-if="isTag && cursor" ref="sentinel" class="sentinel" aria-live="polite">
      <button v-if="error" class="secondary" @click="error = ''; load(true)">다시 시도</button>
      <span v-else-if="loading" class="spinner" role="status" aria-label="불러오는 중"></span>
    </div>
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
      </div>
      <button v-if="fresh" class="primary banner" @click="load()">↑ 새 게시물 {{ fresh }}{{ fresh >= 99 ? '+' : '' }}개</button>
      <p v-if="error && !list.length" class="empty">게시물을 불러오지 못했어요. <button class="blue" @click="load()">다시 시도</button></p>
      <p v-else-if="error" role="alert">{{ error }}</p>
      <div v-if="loading && !list.length" class="stack loading" role="status" aria-label="게시물을 불러오는 중">
        <PostSkeleton v-for="n in 2" :key="n" />
      </div>
      <div v-else-if="!list.length && tab === '팔로잉' && !error" class="empty stack">
        <h2>팔로우한 사람의 게시물이 없어요</h2>
        <button class="blue" @click="switchTab('최신')">최신 글 둘러보기</button>
      </div>
      <div v-else-if="!list.length && !error" class="empty stack">
        <h2>아직 게시물이 없어요</h2>
        <a class="blue" href="#/create">첫 게시물 만들기</a>
      </div>
      <PostCard v-for="item in list" :key="item.id" :post="item" @removed="removed" />
<div v-if="cursor" ref="sentinel" class="sentinel" aria-live="polite">
      <button v-if="error" class="secondary" @click="error = ''; load(true)">다시 시도</button>
      <span v-else-if="loading" class="spinner" role="status" aria-label="불러오는 중"></span>
    </div>
    </section>
    <aside class="stack">
      <div class="row">
        <UserAvatar :handle="session.user.handle" :name="session.user.nickname" />
        <a class="grow" href="#/profile"><b>{{ session.user.handle }}</b><template v-if="otherName(session.user)"><br><span class="muted">{{ otherName(session.user) }}</span></template></a>
        <button class="blue" @click="$emit('logout')">로그아웃</button>
      </div>
      <b class="muted">지금 많이 쓰는 태그</b>
      <p v-if="!trending.length" class="muted">아직 집계된 태그가 없어요.</p>
      <button v-for="(tag, i) in trending.slice(0, 5)" :key="tag.name" class="row" @click="search('#' + tag.name)">{{ i + 1 }} <b class="grow">#{{ tag.name }}</b><small>24시간 {{ tag.post_count_24h }}개</small></button>
      <small>© 2026 tmi</small>
    </aside>
  </div>
</template>
<style scoped>
.home-layout { display: grid; grid-template-columns: minmax(0,470px) 319px; gap: 64px; justify-content: center; }
aside { padding-top: 22px; --size: 44px; }
aside button { font-size: 12px; text-align: left; }
aside > b { margin-top: 20px; }
.banner { justify-self: center; border-radius: 24px; }
.grid { display: grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap: 4px; }
.explore { width: min(1460px,100%); margin: 4px auto 0; }
.explore .grid { grid-template-columns: repeat(5, minmax(0,1fr)); }
.results { gap: 12px; }
.results .searchbar { margin-bottom: 24px; }
.tile { display: block; position: relative; aspect-ratio: 1; opacity: 1; overflow: hidden; }
.tile > span { display: none; position: absolute; inset: 0; align-items: center; justify-content: center; gap: 6px; background: #0006; color: white; font-weight: 700; }
.tile > span svg { fill: currentColor; }
.tile:is(:hover,:focus-visible) > span { display: flex; }
.tile.skeleton { border-radius: 0; }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
.results .empty { width: min(650px,100%); margin: auto; }
.suggest { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; border-top: 1px solid var(--line); padding: 16px 0; }
.suggest b { margin-right: auto; }
.single { width: min(1180px, 94vw); max-height: 94dvh; overflow: auto; background: white; border-radius: 8px; }
.single > a { position: fixed; top: 12px; right: 12px; color: white; font-size: 30px; }
@media(max-width: 1100px) {
  .explore .grid { grid-template-columns: repeat(3, minmax(0,1fr)); }
}
@media(max-width: 995px) {
  .home-layout { grid-template-columns: minmax(0,470px); }
  aside { display: none; }
}
</style>

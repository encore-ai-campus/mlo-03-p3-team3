<script setup>
import { computed, onUnmounted, provide, ref } from 'vue'
import { posts, discovery, otherName } from '../../api/user'
import { bindResults, searchHeaders, trackResult } from '../../tracking/search'
import { session, search } from '../../stores/session'
import { cameBack, postOrigin } from '../../stores/postOrigin'
import { useEscape } from '../../composables/escape'
import { useInfiniteScroll } from '../../composables/infinite'
import { useKeepPlace } from '../../composables/place'
import { appendNew, countLabel, enterPage, forgetFeeds, forgetPost, interestOf, placeAds, recall, rememberFeed, shareReactions } from './list'
import RequerySuggestions from '../search/RequerySuggestions.vue'
import { confirmedEmpty } from '../search/requery'
import LoadFailed from '../../components/common/LoadFailed.vue'
import UserIcon from '../../components/common/UserIcon.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'
import PostCard from '../../components/common/PostCard.vue'
import AdCard from './AdCard.vue'
import HiddenNotice from './HiddenNotice.vue'
import PostSkeleton from '../../components/common/PostSkeleton.vue'
import PostMedia from '../../components/common/PostMedia.vue'
import SearchBar from '../search/SearchBar.vue'
import SearchCorrection from '../search/SearchCorrection.vue'

const props = defineProps({ page: { type: String, required: true }, param: { type: String, default: '' } })
const emit = defineEmits(['logout', 'post-deleted'])
const TABS = { 추천: 'recommended', 최신: 'latest', 팔로잉: 'following' }
const SCOPES = { 전체: 'all', 게시글: 'posts', 사용자: 'users', 해시태그: 'tags' }
const SORTS = { 최신순: 'latest', 인기순: 'popular' }
const tab = ref('추천')
const scope = ref('전체')
const sort = ref('최신순')
const list = ref([])
const ads = ref([])
const cursor = ref(null)
const loading = ref(false)
const error = ref('')
const gone = ref(false)
const fresh = ref(0)
const result = ref(null)
let searchContext = null
const trending = ref([])
const interests = ref([])
const isTag = props.param.startsWith('#')
// 탭이나 정렬을 바꾼 뒤 늦게 도착한 이전 응답은 버린다.
let ticket = 0

async function load(more = false) {
  const mine = ++ticket
  loading.value = true
  error.value = ''
  try {
    const next = more ? cursor.value : undefined
    const page = props.page === 'search' && isTag
      ? await posts.byTag(props.param.slice(1), next)
      : await posts.feed(props.page === 'explore' ? 'recommended' : TABS[tab.value], next, props.page === 'home')
    if (mine !== ticket) return
    // 추천 목록의 번호를 글마다 달아 둔다. 노출을 보낼 때 추천한 이유와 잇는 값이다.
    const { feed_request_id } = page
    if (feed_request_id) page.items = page.items.map(item => ({ ...item, feed_request_id }))
    const slots = placeAds(more ? list.value : [], page)
    ads.value = more ? [...ads.value, ...slots] : slots
    list.value = more ? appendNew(list.value, page.items) : page.items
    cursor.value = page.next_cursor
    fresh.value = 0
  } catch (err) {
    if (mine === ticket) error.value = err.message
  } finally {
    if (mine === ticket) loading.value = false
  }
}
async function runSearch(more = false, refinement = false) {
  const mine = ++ticket
  loading.value = true
  error.value = ''
  try {
    const page = await discovery.search(props.param, SCOPES[scope.value], more ? cursor.value : undefined,
      scope.value === '게시글' ? SORTS[sort.value] : undefined,
      searchHeaders(more || refinement ? searchContext : undefined))
    if (mine !== ticket) return
    bindResults(page)
    searchContext = page.tracking?.context ?? null
    // 개수는 첫 쪽에만 오므로 이어 받을 때는 항목만 붙인다.
    result.value = more ? { ...result.value, items: appendNew(result.value.items, page.items) } : page
    cursor.value = page.next_cursor
  } catch (err) {
    if (mine === ticket) error.value = err.message
  } finally {
    if (mine === ticket) loading.value = false
  }
}
function switchTab(label) {
  tab.value = label
  list.value = []
  ads.value = []
  cursor.value = null
  fresh.value = 0
  window.scrollTo(0, 0)
  load()
}
function switchScope(label) {
  scope.value = label
  result.value = null
  cursor.value = null
  runSearch(false, true)
}
function repeatSearch() {
  if (isTag || loading.value) return
  scope.value = '전체'
  sort.value = '최신순'
  searchContext = null
  result.value = null
  cursor.value = null
  runSearch()
}
function switchSort(label) {
  sort.value = label
  switchScope(scope.value)
}
async function checkNew() {
  // 추천은 최신순이 아니라서 "새 게시물" 수를 셀 기준이 없다.
  const currentTab = tab.value
  const newest = list.value[0]?.id
  if (newest == null || currentTab === '추천') return
  try {
    const { count } = await posts.newCount(TABS[currentTab], newest)
    if (tab.value === currentTab && list.value[0]?.id === newest) fresh.value = count
  } catch {
    // 배너 숫자는 실패해도 화면을 막지 않는다.
  }
}
// 피드·탐색·검색 목록은 끝까지 스크롤하면 다음 쪽을 자동으로 불러온다.
function next() {
  return props.page === 'search' && !isTag ? runSearch(true) : load(true)
}
function more() {
  if (!loading.value && cursor.value && !error.value) next()
}
const { sentinel } = useInfiniteScroll(more, loading)
function removed(id, blocked) {
  list.value = list.value.filter(item => item.id !== id)
  if (!blocked) emit('post-deleted')
}

const single = ref(null)
const owner = session.user?.handle
const origin = postOrigin()
// 게시물에서 돌아오면 목록을 복원하고 프로필·태그에서 뒤로 가면 같은 검색으로 다시 조회한다.
const keepKey = props.page === 'search' ? 'search/' + props.param : props.page
const entered = enterPage(props.page, owner)
const kept = props.page === 'search' ? cameBack() ? recall(keepKey, owner) : null : entered
useKeepPlace(kept, top => {
  if (props.page === 'post' || !list.value.length && !result.value) return
  rememberFeed(keepKey, {
    tab: tab.value, scope: scope.value, sort: sort.value, list: list.value, ads: ads.value, result: result.value, searchContext, cursor: cursor.value, top, owner,
  })
})
if (kept) {
  tab.value = kept.tab
  scope.value = kept.scope
  sort.value = kept.sort
  list.value = kept.list
  ads.value = kept.ads
  result.value = kept.result
  searchContext = kept.searchContext ?? null
  cursor.value = kept.cursor
  if (props.page === 'home') loadTrending()
} else if (props.page === 'post') {
  loadSingle()
} else if (props.page === 'search') {
  if (isTag) load()
  else {
    const id = history.state?.searchId
    const previous = id && recall(keepKey, owner)
    if (previous && previous.result?.search_id === id) {
      scope.value = previous.scope
      sort.value = previous.sort
      searchContext = previous.searchContext
      runSearch(false, true)
    } else runSearch()
  }
} else if (props.page === 'explore') {
  load()
} else {
  load()
  loadTrending()
}
async function loadSingle() {
  error.value = ''
  gone.value = false
  try {
    single.value = await posts.get(props.param)
    shareReactions(single.value)
  } catch (err) {
    error.value = err.message
    gone.value = err.status === 404
  }
}
function loadTrending() {
  discovery.trendingTags().then(data => { trending.value = data.items }).catch(() => {})
  discovery.interestTags().then(data => { interests.value = data.items }).catch(() => {})
}
const timer = props.page === 'home' ? setInterval(checkNew, 30000) : null
onUnmounted(() => clearInterval(timer))

const sections = computed(() => result.value?.sections || null)
const resultCount = computed(() => isTag ? list.value.length : countLabel(result.value, SCOPES[scope.value]))
const noResult = computed(() => isTag ? !list.value.length : !!result.value && parseInt(resultCount.value) === 0)
const foundUsers = computed(() => sections.value?.users || (scope.value === '사용자' ? result.value?.items || [] : []))
const foundTags = computed(() => sections.value?.tags || (scope.value === '해시태그' ? result.value?.items || [] : []))
const foundPosts = computed(() => isTag ? list.value
  : sections.value?.posts || (scope.value === '게시글' ? result.value?.items || [] : []))
const suggestedTags = computed(() => result.value?.suggestions?.tags || [])
const requeries = ref([])
provide('searchReformulations', requeries)

// 게시물 상세는 모달이라 Esc로 닫고, 열기 전 화면으로 돌아간다.
function closePost() {
  location.hash = origin
}
useEscape(() => { if (props.page === 'post') closePost() })
function removedHere(id, blocked) {
  if (blocked) forgetFeeds()
  else {
    forgetPost(id)
    emit('post-deleted')
  }
  closePost()
}
</script>
<template>
  <div v-if="page === 'post'" class="shade">
    <div class="single">
      <a :href="origin" aria-label="닫기">×</a>
      <PostCard v-if="single" :post="single" detail surface="post_detail" @removed="removedHere" />
      <p v-else-if="gone" class="empty">{{ error }}</p>
      <LoadFailed v-else-if="error" what="게시물을" :detail="error" @retry="loadSingle" />
      <div v-else class="loading" role="status" aria-label="게시물을 불러오는 중"><PostSkeleton detail /></div>
    </div>
  </div>
  <section v-else-if="page === 'explore'" class="explore">
    <h1 class="sr-only">탐색</h1>
    <SearchBar />
    <LoadFailed v-if="error && !list.length" what="게시물을" :detail="error" @retry="load()" />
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
    <SearchBar :value="param" @repeat="repeatSearch" />
    <h1>{{ param }}</h1>
    <p v-if="isTag ? list.length : result" class="muted">검색 결과 {{ resultCount }}건</p>
    <SearchCorrection v-if="!isTag && !loading && !error && noResult" :phrase="param" />
    <div v-if="!isTag" class="tabs">
      <button v-for="(_, label) in SCOPES" :key="label" :aria-pressed="scope === label" :disabled="loading && !result && !searchContext" @click="switchScope(label)">{{ label }}</button>
    </div>
    <LoadFailed v-if="error && !(isTag ? list.length : result)" what="검색 결과를" :detail="error" @retry="isTag ? load() : runSearch(false, !!searchContext)" />
    <div v-else-if="loading && !(isTag ? list.length : result)" class="grid loading" role="status" aria-label="검색 결과를 불러오는 중"><span v-for="n in 10" :key="n" class="tile skeleton"></span></div>
    <template v-if="foundUsers.length">
      <h2>사용자</h2>
      <a v-for="user in foundUsers" @click="trackResult(user, result.search_id)" @auxclick.middle="trackResult(user)" :key="user.handle" :href="'#/profile/' + user.handle" class="row"><UserAvatar :handle="user.handle" :name="user.nickname" :src="user.avatar_url || ''" /><span><b>{{ user.handle }}</b><template v-if="otherName(user)"><br><small>{{ otherName(user) }}</small></template></span></a>
    </template>
    <template v-if="foundTags.length">
      <h2>해시태그</h2>
      <button v-for="tag in foundTags" :key="tag.name" class="row" @click="trackResult(tag, result.search_id); search('#' + tag.name)">#{{ tag.name }} · 게시물 {{ tag.post_count }}</button>
    </template>
    <template v-if="foundPosts.length">
      <div class="row"><h2 class="grow">게시글</h2>
        <div v-if="scope === '게시글'" class="tabs sorts">
          <button v-for="(_, label) in SORTS" :key="label" :aria-pressed="sort === label" @click="switchSort(label)">{{ label }}</button>
        </div>
      </div>
      <div class="grid">
        <a v-for="item in foundPosts" @click="trackResult(item)" @auxclick.middle="trackResult(item)" :key="item.id" class="tile" :href="'#/post/' + item.id" :aria-label="item.title">
          <PostMedia :post="item" thumbnail />
          <span><UserIcon name="heart" />{{ item.like_count }} <UserIcon name="comment" />{{ item.comment_count }}</span>
        </a>
      </div>
      <button v-if="scope === '전체' && !isTag && (result?.counts?.posts || 0) > foundPosts.length" class="secondary" @click="switchScope('게시글')">게시글 더 보기</button>
    </template>
    <div v-if="cursor && (isTag || result)" ref="sentinel" class="sentinel" aria-live="polite">
      <button v-if="error" class="secondary" @click="error = ''; next()">다시 시도</button>
      <span v-else-if="loading" class="spinner" role="status" aria-label="불러오는 중"></span>
    </div>
    <div v-if="!loading && !error && noResult" class="empty stack">
      <h2>‘{{ param }}’ 검색 결과가 없어요</h2>
      <p>검색어의 철자를 확인하거나 비슷한 태그로 검색해 보세요.</p>
      <RequerySuggestions v-if="!isTag && confirmedEmpty(result, SCOPES[scope])"
        :phrase="param" @candidates="requeries = $event" />
      <div v-if="suggestedTags.length" class="suggest"><b>비슷한 공개 태그</b>
        <button v-for="tag in suggestedTags.slice(0, 3)" :key="tag" class="secondary" @click="search('#' + tag)">#{{ tag }}</button>
      </div>
      <div class="suggest"><b>이 주제로 첫 글 쓰기</b><a class="primary" :href="'#/create/' + encodeURIComponent(param.replace(/^#/, ''))">글쓰기</a></div>
    </div>
  </section>
  <div v-else class="home-layout">
    <section class="stack" aria-labelledby="home-heading">
      <h1 id="home-heading" class="sr-only">홈</h1>
      <div class="tabs">
        <button v-for="(_, label) in TABS" :key="label" :aria-pressed="tab === label" @click="switchTab(label)">{{ label }}</button>
      </div>
      <button v-if="fresh" class="primary banner" @click="load()">↑ 새 게시물 {{ fresh }}{{ fresh >= 99 ? '+' : '' }}개</button>
      <LoadFailed v-if="error && !list.length" what="게시물을" :detail="error" @retry="load()" />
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
      <template v-for="(item, i) in list" :key="item.id">
        <HiddenNotice v-if="item.unwanted" title="이 게시물을 숨겼어요" note="추천에 다시 나오지 않아요." :restore="() => posts.hide(item.id, false)" @undo="item.unwanted = false" />
        <PostCard v-else :post="item" :surface="'home_' + TABS[tab]" :position="i + 1" :interest="tab === '추천' ? interestOf(item, interests) : ''" @removed="removed" @unwanted="item.unwanted = true" />
        <AdCard v-for="ad in ads.filter(slot => slot.after === item.id)" :key="ad.impression_token" v-model:hidden="ad.hidden" :ad="ad" :surface="'home_' + TABS[tab]" :position="i + 2" />
      </template>
      <p v-if="tab === '추천' && list.length && !cursor && !loading" class="empty muted">추천 게시물을 모두 봤어요. 새로고침하면 다른 게시물이 나와요.</p>
      <div v-if="cursor" ref="sentinel" class="sentinel" aria-live="polite">
        <button v-if="error" class="secondary" @click="error = ''; load(true)">다시 시도</button>
        <span v-else-if="loading" class="spinner" role="status" aria-label="불러오는 중"></span>
      </div>
    </section>
    <aside class="stack" aria-label="내 계정과 인기 태그">
      <div class="row">
        <UserAvatar :handle="session.user.handle" :name="session.user.nickname" :src="session.user.avatar_url || ''" />
        <a class="grow" href="#/profile"><b>{{ session.user.handle }}</b><template v-if="otherName(session.user)"><br><span class="muted">{{ otherName(session.user) }}</span></template></a>
        <button class="blue" @click="$emit('logout')">로그아웃</button>
      </div>
      <template v-if="interests.length">
        <b class="muted">내 관심 태그</b>
        <div class="chips"><button v-for="tag in interests.slice(0, 5)" :key="tag.name" @click="search('#' + tag.name)">#{{ tag.name }}</button></div>
      </template>
      <b class="muted">지금 많이 쓰는 태그</b>
      <p v-if="!trending.length" class="muted">아직 집계된 태그가 없어요.</p>
      <button v-for="(tag, i) in trending.slice(0, 5)" :key="tag.name" class="row" @click="search('#' + tag.name)"><span class="rank">{{ i + 1 }}</span><b class="grow">#{{ tag.name }}</b></button>
      <small>© 2026 tmi</small>
    </aside>
  </div>
</template>
<style scoped>
.home-layout { display: grid; grid-template-columns: minmax(0,560px) 320px; gap: 56px; justify-content: center; }
aside { position: sticky; top: 0; align-self: start; padding-top: 22px; --size: 44px; }
aside > button { min-height: 40px; font-size: 14px; text-align: left; }
aside > button .rank { flex: none; min-width: 24px; height: 24px; border-radius: 12px; background: var(--blue); color: white; font-size: 12px; font-weight: 700; line-height: 24px; text-align: center; }
aside > b { margin-top: 20px; }
/* 관심 태그는 순위가 없어 줄 대신 알약 모양으로 모아 둔다. */
.chips { display: flex; flex-wrap: wrap; gap: 8px; }
.chips button { max-width: 100%; min-height: 32px; padding: 0 12px; border-radius: 16px; background: #efefef; font-size: 14px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chips button:hover { background: #e2e2e2; }
aside .blue { min-height: 32px; padding: 0 12px; border-radius: 16px; font-size: 12px; }
aside .blue:hover { opacity: 1; background: #f0f5ff; }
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
.single { width: min(1180px, 94vw); max-height: 94dvh; overflow: auto; background: white; border-radius: 16px; }
/* 글만 있는 글은 사진 칸이 없으니 좁게 연다. */
.single > a { position: fixed; top: 12px; right: 12px; color: white; font-size: 30px; }
@media(max-width: 1100px) {
  .explore .grid { grid-template-columns: repeat(3, minmax(0,1fr)); }
}
@media(max-width: 995px) {
  .home-layout { grid-template-columns: minmax(0,560px); }
  aside { display: none; }
}
</style>

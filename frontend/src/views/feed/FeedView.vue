<script setup>
import { computed, ref } from 'vue'
import { me, people, state, posts, follow, topics, search, alerts } from '../../stores/demo'
import UserAvatar from '../../components/common/UserAvatar.vue'
import PostCard from '../../components/common/PostCard.vue'
import PostMedia from '../../components/common/PostMedia.vue'

const props = defineProps({ page: { type: String, required: true }, param: { type: String, default: '' } })
defineEmits(['logout'])
const tab = ref('최신')
const scope = ref('전체')
const query = ref(props.param)
const panel = ref('')
const banner = ref(true)
const suggestions = computed(() => people.value.filter(user => user !== me.value))
const word = props.param.toLowerCase().replace(/^#/, '')
const matches = computed(() => people.value.filter(user => [user.handle, user.nickname].some(value => value.toLowerCase().includes(word))))
const results = computed(() => posts.value.filter(post => [post.title, post.content, ...post.tags].some(text => text.toLowerCase().includes(word))))
const matchingTags = computed(() => topics.value.filter(([tag]) => tag.includes(word)))
const resultCount = computed(() => {
  const counts = { 사용자: matches.value.length, 게시글: results.value.length, 해시태그: matchingTags.value.length }
  return counts[scope.value] ?? Object.values(counts).reduce((sum, count) => sum + count, 0)
})
const list = computed(() => {
  if (props.page === 'post') return posts.value.filter(post => String(post.id) === props.param)
  return posts.value.filter(post => tab.value === '최신' || me.value.following.includes(post.author))
})
</script>
<template>
  <div v-if="page === 'post'" class="shade">
    <div class="single">
      <a href="#/home" aria-label="닫기">×</a>
      <PostCard v-for="item in list" :key="item.id" :post="item" detail />
      <p v-if="!list.length">게시물을 찾을 수 없어요.</p>
    </div>
  </div>
  <section v-else-if="page === 'search'" class="center stack results">
    <form class="row" @submit.prevent="search(query)">
      <input v-model.trim="query" type="search" aria-label="검색어" placeholder="검색" maxlength="50" required>
      <button class="primary">검색</button>
    </form>
    <h1>{{ param }}</h1>
    <p class="muted">검색 결과 {{ resultCount }}건</p>
    <div class="tabs">
        <button v-for="label in ['전체', '게시글', '사용자', '해시태그']" :key="label" :aria-pressed="scope === label" @click="scope = label">{{ label }}</button>
      </div>
      <template v-if="['전체', '사용자'].includes(scope) && matches.length">
        <h2>사용자</h2>
        <a v-for="user in matches" :key="user.handle" :href="'#/profile/' + user.handle" class="row"><UserAvatar :handle="user.handle" />{{ user.handle }} · {{ user.nickname }}</a>
      </template>
      <template v-if="['전체', '해시태그'].includes(scope) && matchingTags.length">
        <h2>해시태그</h2>
        <button v-for="[tag, count] in matchingTags" :key="tag" class="row" @click="search('#' + tag)">#{{ tag }} · 게시물 {{ count }}</button>
      </template>
      <template v-if="['전체', '게시글'].includes(scope) && results.length">
        <h2>게시글</h2>
        <div class="grid"><a v-for="item in results" :key="item.id" :href="'#/post/' + item.id"><PostMedia :post="item" thumbnail /></a></div>
      </template>
      <div v-if="!resultCount" class="empty stack">
        <h2>‘{{ param }}’ 검색 결과가 없어요</h2>
        <p>검색어의 철자를 확인하거나 비슷한 태그로 검색해 보세요.</p>
        <div class="suggest"><b>범위 넓혀서 다시 찾기</b><a class="secondary" href="#/search">전체에서 찾기</a></div>
        <div class="suggest"><b>비슷한 공개 태그</b>
          <button v-for="[tag] in topics.slice(0, 3)" :key="tag" class="secondary" @click="search('#' + tag)">#{{ tag }}</button>
        </div>
        <div class="suggest"><b>이 주제로 첫 글 쓰기</b><a class="primary" :href="'#/create/' + encodeURIComponent(word)">글쓰기</a></div>
      </div>
  </section>
  <div v-else class="home-layout">
    <section class="stack">
      <div class="tabs">
        <button v-for="label in ['최신','팔로잉']" :key="label" :aria-pressed="tab === label" @click="tab = label">{{ label }}</button>
        <button class="mobile" @click="panel = '알림'">알림</button>
      </div>
      <button v-if="banner && tab === '최신' && list.length >= 3" class="primary banner" @click="banner = false">↑ 새 게시물 3개</button>
      <div v-if="!list.length && tab === '팔로잉'" class="empty stack">
        <h2>{{ me.following.length ? '팔로우한 사람의 게시물이 없어요' : '팔로우한 사람이 아직 없어요' }}</h2>
        <button class="blue" @click="tab = '최신'">최신 글 둘러보기</button>
      </div>
      <div v-else-if="!list.length" class="empty stack">
        <h2>아직 게시물이 없어요</h2>
        <a class="blue" href="#/create">첫 게시물 만들기</a>
      </div>
      <PostCard v-for="item in list" :key="item.id" :post="item" />
    </section>
    <aside class="stack">
      <div class="row">
        <UserAvatar :handle="state.current" />
        <a class="grow" href="#/profile"><b>{{ state.current }}</b><br><span class="muted">{{ me.nickname }}</span></a>
        <button @click="panel = '알림'">알림</button>
        <button class="blue" @click="$emit('logout')">로그아웃</button>
      </div>
      <div class="row"><b class="grow muted">회원님을 위한 추천</b><button @click="panel = '추천'">모두 보기</button></div>
      <div v-for="user in suggestions.slice(0, 4)" :key="user.handle" class="row">
        <UserAvatar :handle="user.handle" />
        <a class="grow" :href="'#/profile/' + user.handle"><b>{{ user.handle }}</b><br><small>{{ user.bio }}</small></a>
        <button class="blue" @click="follow(user)">{{ me.following.includes(user.handle) ? '팔로잉' : '팔로우' }}</button>
      </div>
      <b class="muted">지금 많이 찾는 태그</b>
      <button v-for="(tag, i) in ['축구','야간버스','첫눈']" :key="tag" class="row" @click="search('#' + tag)">{{ i + 1 }} <b class="grow">#{{ tag }}</b><small>{{ ['검색 300회','급상승','새로 등장'][i] }}</small></button>
      <small>© 2026 tmi</small>
    </aside>
    <div v-if="panel" class="shade" @click.self="panel = ''">
      <div class="dialog">
        <h2>{{ panel }}</h2>
        <template v-if="panel === '알림'">
          <p v-if="!alerts.length">새 알림이 없어요.</p>
          <a v-for="item in alerts" :key="item.id" :href="item.post ? '#/post/' + item.post : '#/profile/' + item.actor">{{ item.actor }}님이 {{ item.text }}</a>
        </template>
        <template v-else>
          <a v-for="user in suggestions" :key="user.handle" :href="'#/profile/' + user.handle">{{ user.handle }}</a>
        </template>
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
@media(max-width: 995px) {
  .home-layout { grid-template-columns: minmax(0,470px); }
  aside { display: none; }
  .mobile { display: block; margin-left: auto; }
}
</style>

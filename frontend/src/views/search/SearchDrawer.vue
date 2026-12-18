<script setup>
import { computed, onMounted, ref } from 'vue'
import { account, me, topics, visible, search } from '../../stores/demo'
import UserAvatar from '../../components/common/UserAvatar.vue'

const input = ref(null)
const query = ref('')
const popular = computed(() => [...new Set(['축구', '야간버스', '첫눈', '조기축구', '편의점', ...topics.value.map(([tag]) => tag)])].slice(0, 5))
const recent = computed(() => me.value.recent.filter(item => !account(item) || visible(item)))

function open(entry) {
  if (account(entry)) location.hash = '/profile/' + entry
  else search(entry)
}
function close() {
  location.hash = '/home'
}
onMounted(() => input.value.focus())
</script>

<template>
  <div class="scrim" @click.self="close" @keydown.esc="close">
    <section class="drawer" role="dialog" aria-labelledby="search-heading">
      <form @submit.prevent="search(query)">
        <div class="row"><h1 id="search-heading" class="grow">검색</h1><button type="button" aria-label="검색 닫기" @click="close">×</button></div>
        <div class="field">
          <input ref="input" v-model.trim="query" placeholder="검색" maxlength="50" aria-label="검색어" required>
          <button v-if="query" type="button" aria-label="검색어 지우기" @click="query = ''; input.focus()"><span>×</span></button>
        </div>
        <button v-if="query" class="submit">↵ <b>{{ query }}</b> 검색하기 (Enter)</button>
      </form>
      <div class="history">
        <div class="row"><h2 class="grow">최근 검색 항목</h2><button v-if="recent.length" class="blue" @click="me.recent = []">모두 지우기</button></div>
        <p v-if="!recent.length" class="empty muted">최근 검색 내역 없음</p>
        <div v-for="entry in recent" :key="entry" class="row record">
          <button class="row grow" @click="open(entry)">
            <UserAvatar v-if="account(entry)" :handle="entry" />
            <span v-else class="mark">{{ entry.startsWith('#') ? '#' : '검색' }}</span>
            <span><b>{{ entry }}</b><br>
              <small v-if="account(entry)">{{ account(entry).nickname }} {{ me.following.includes(entry) ? '· 팔로잉' : '' }}</small>
              <small v-else-if="entry.startsWith('#')">게시물 {{ topics.find(([tag]) => tag === entry.slice(1))?.[1] || 0 }}개</small>
              <small v-else>검색어</small>
            </span>
          </button>
          <button :aria-label="entry + ' 검색 기록 삭제'" @click="me.recent = me.recent.filter(value => value !== entry)">×</button>
        </div>
        <h2>지금 많이 찾는 태그</h2>
        <div class="tags"><button v-for="tag in popular" :key="tag" @click="search('#' + tag)">#{{ tag }}</button></div>
      </div>
    </section>
  </div>
</template>
<style scoped>
.scrim { position: fixed; inset: 0 0 0 var(--side); background: #ffffff73; z-index: 3; }
.drawer { width: min(397px,100%); height: 100%; background: white; border-radius: 0 16px 16px 0; box-shadow: 4px 0 24px #0002; overflow: auto; }
form, .history { padding: 24px 16px 20px 24px; }
form { border-bottom: 1px solid var(--line); }
.field { margin-top: 24px; position: relative; }
.field input { background: #efefef; font-size: 15px; height: 40px; padding: 0 42px 0 16px; border-radius: 8px; border: 0; }
.field button { position: absolute; right: 0; top: 0; }
.field span { background: #aaa; color: white; width: 24px; height: 24px; line-height: 22px; border-radius: 50%; }
button[aria-label] { font-size: 21px; color: var(--muted); }
.submit { margin-top: 10px; font-size: 13px; }
h2 { font-size: 16px; }
.history > .row:first-child { margin-bottom: 10px; }
.record { min-height: 60px; --size: 44px; }
.record button { text-align: left; }
.mark { width: 44px; height: 44px; border-radius: 50%; border: 1px solid var(--line); display: grid; place-items: center; font-size: 13px; }
.history > h2 { margin: 24px 0 10px; }
.tags { display: flex; flex-wrap: wrap; gap: 8px; }
.tags button { background: #efefef; border-radius: 30px; padding: 8px 12px; font-weight: 700; font-size: 13px; }
@media(max-width:720px) { .drawer { width: 100%; border-radius: 0; } .scrim { bottom: calc(57px + env(safe-area-inset-bottom)); } }
</style>

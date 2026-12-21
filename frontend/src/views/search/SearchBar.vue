<script setup>
import { ref } from 'vue'
import { discovery } from '../../api/user'
import { recentSearches, saveRecent, search } from '../../stores/session'
import UserIcon from '../../components/common/UserIcon.vue'

// 탐색·검색 결과 화면 맨 위 가운데 검색창. Enter로 검색하고, 비어 있을 때 최근 검색과 인기 태그를 펼친다.
const props = defineProps({ value: { type: String, default: '' }, autofocus: Boolean })
const query = ref(props.value)
const open = ref(false)
const recent = ref([])
const popular = ref([])
let loaded = false

function show() {
  open.value = true
  recent.value = recentSearches()
  if (!loaded) {
    loaded = true
    discovery.trendingTags().then(data => { popular.value = data.items.slice(0, 5) }).catch(() => {})
  }
}
function hide(event) {
  if (!event.currentTarget.contains(event.relatedTarget)) open.value = false
}
function go(value) {
  open.value = false
  search(value)
}
function clear(entry) {
  recent.value = entry ? recent.value.filter(value => value !== entry) : []
  saveRecent(recent.value)
}
</script>

<template>
  <form class="searchbar" role="search" @submit.prevent="go(query)" @focusin="show" @focusout="hide" @keydown.esc="open = false">
    <label>
      <UserIcon name="search" />
      <input v-model.trim="query" type="search" placeholder="검색" aria-label="검색어" maxlength="50" enterkeyhint="search" :autofocus="autofocus" required>
      <button v-if="query" type="button" class="clear" aria-label="검색어 지우기" @click="query = ''">×</button>
    </label>
    <div v-if="open && !query" class="dropdown">
      <div class="row"><b class="grow">최근 검색 항목</b><button v-if="recent.length" type="button" class="blue" @click="clear()">모두 지우기</button></div>
      <p v-if="!recent.length" class="muted">최근 검색 내역 없음</p>
      <div v-for="entry in recent" :key="entry" class="row record">
        <button type="button" class="grow" @click="go(entry)">{{ entry }}</button>
        <button type="button" :aria-label="entry + ' 검색 기록 삭제'" @click="clear(entry)">×</button>
      </div>
      <template v-if="popular.length">
        <b>지금 많이 쓰는 태그</b>
        <div class="tags"><button v-for="tag in popular" :key="tag.name" type="button" @click="go('#' + tag.name)">#{{ tag.name }}</button></div>
      </template>
    </div>
  </form>
</template>

<style scoped>
.searchbar { position: relative; width: min(822px, 100%); margin: 0 auto 28px; }
label { display: flex; align-items: center; gap: 8px; height: 44px; padding: 0 12px 0 16px; border-radius: 999px; background: #efefef; color: var(--muted); }
label svg { width: 18px; height: 18px; flex: none; }
input { flex: 1; border: 0; background: transparent; padding: 0; font-size: 15px; color: #000; }
input:focus { outline: none; }
input::-webkit-search-cancel-button { display: none; }
label:focus-within { outline: 2px solid var(--blue); outline-offset: 2px; }
.clear { min-width: 24px; min-height: 24px; width: 24px; height: 24px; border-radius: 50%; background: #c7c7c7; color: white; font-size: 14px; }
.dropdown { position: absolute; z-index: 3; left: 0; right: 0; top: 52px; background: white; border-radius: 16px; box-shadow: 0 4px 24px #0002; padding: 16px; display: grid; gap: 8px; }
.record button:first-child { text-align: left; padding: 6px 0; }
.record button:last-child { color: var(--muted); font-size: 18px; }
.tags { display: flex; flex-wrap: wrap; gap: 8px; }
.tags button { background: #efefef; border-radius: 999px; padding: 6px 12px; font-weight: 700; font-size: 13px; }
</style>

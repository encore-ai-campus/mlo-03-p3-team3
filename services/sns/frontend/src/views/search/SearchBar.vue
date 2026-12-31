<script setup>
import { computed, nextTick, ref, useId } from 'vue'
import { useAutocomplete } from './autocomplete'
import { discovery } from '../../api/user'
import { recentSearches, saveRecent, search } from '../../stores/session'
import UserIcon from '../../components/common/UserIcon.vue'

// 탐색·검색 결과 화면 맨 위 가운데 검색창. Enter로 검색하고, 비어 있을 때 최근 검색과 인기 태그를 펼친다.
const props = defineProps({ value: { type: String, default: '' } })
const emit = defineEmits(['repeat'])
const query = ref(props.value)
const input = ref(null)
const open = ref(false)
const composing = ref(false)
const { items, active, update, cancel, move } = useAutocomplete()
const listId = useId()
const expanded = computed(() => open.value && items.value.length > 0)
const recent = ref([])
const popular = ref([])
let loaded = false

function show() {
  open.value = true
  update(query.value, composing.value)
  recent.value = recentSearches()
  if (!loaded) {
    loaded = true
    discovery.trendingTags().then(data => { popular.value = data.items.slice(0, 5) }).catch(() => {})
  }
}
function close() {
  open.value = false
  cancel()
}
function hide(event) {
  if (!event.currentTarget.contains(event.relatedTarget)) close()
}
function edit(event) {
  query.value = event.target.value
  if (document.activeElement !== event.target) return
  open.value = true
  update(query.value, composing.value || event.isComposing)
}
function erase() {
  query.value = ''
  input.value.focus()
  show()
}
function keydown(event) {
  if (event.isComposing || composing.value || event.keyCode === 229) return
  if (event.key === 'Escape' && open.value) {
    event.preventDefault()
    close()
  }
  if (event.target !== input.value || !['ArrowDown', 'ArrowUp'].includes(event.key)) return
  if (!open.value) show()
  if (!expanded.value) return
  event.preventDefault()
  move(event.key === 'ArrowDown' ? 1 : -1)
  nextTick(() => document.getElementById(listId + '-' + active.value)?.scrollIntoView({ block: 'nearest' }))
}
function go(value) {
  if (composing.value) return
  const text = value.trim()
  if (!text) return
  close()
  query.value = text
  search(text)
  // 같은 검색어를 다시 제출하면 주소가 변하지 않아 별도로 조회한다.
  if (text === props.value) emit('repeat')
}
function clear(entry) {
  recent.value = entry ? recent.value.filter(value => value !== entry) : []
  saveRecent(recent.value)
}
</script>

<template>
  <form class="searchbar" role="search" @submit.prevent="go(items[active] ?? query)" @focusout="hide" @keydown="keydown">
    <label class="bare-field">
      <UserIcon name="search" />
      <input
        ref="input" :value="query" type="search" placeholder="검색" aria-label="검색어" maxlength="50" enterkeyhint="search" required
        role="combobox" autocomplete="off" aria-autocomplete="list" :aria-expanded="expanded"
        :aria-controls="expanded ? listId : undefined" :aria-activedescendant="active >= 0 ? listId + '-' + active : undefined"
        @focus="show" @click="!open && show()" @input="edit"
        @compositionstart="composing = true; cancel()" @compositionend="composing = false; edit($event)"
      >
      <button v-if="query" type="button" class="clear" aria-label="검색어 지우기" @mousedown.prevent @click="erase">×</button>
    </label>
    <div v-if="expanded" class="dropdown suggestions" @mousedown.prevent>
      <div :id="listId" role="listbox" aria-label="추천 검색어">
        <button
          v-for="(word, index) in items" :id="listId + '-' + index" :key="word" type="button"
          role="option" :aria-selected="active === index" tabindex="-1" @click="go(word)"
        >{{ word }}</button>
      </div>
      <button type="button" class="muted dismiss" @click="close">자동완성 닫기</button>
    </div>
    <div v-else-if="open && !composing && !query.trim()" class="dropdown">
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
.searchbar { position: relative; width: min(822px, 100%); margin: 0 auto 36px; }
/* 한 겹의 회색 알약. 포커스는 배경이 살짝 진해지는 것으로만 알린다. */
label { height: 44px; padding: 0 12px 0 16px; border-radius: 999px; background: #efefef; color: var(--muted); transition: background-color 220ms cubic-bezier(.22, 1, .36, 1); }
label:focus-within { background: #e6e6e6; }
label svg { width: 18px; height: 18px; flex: none; }
input { font-size: 15px; color: #000; }
input::placeholder { color: #8e8e8e; }
.clear { min-width: 24px; min-height: 24px; width: 24px; height: 24px; border-radius: 50%; background: #737373; color: white; font-size: 14px; }
/* 펼침 상자: 얇은 테두리와 아래로 길게 퍼지는 옅은 그림자(uiverse Cirrus cloud search 참고) */
.dropdown { position: absolute; z-index: 3; left: 0; right: 0; top: 52px; background: white; border: 1px solid #efefef; border-radius: 16px; box-shadow: 0 1px 1px rgba(0,0,0,.03), 0 18px 36px -22px rgba(0,0,0,.22); padding: 16px; display: grid; gap: 8px; }
.suggestions { padding: 8px; gap: 0; max-height: min(340px, 50dvh); overflow-y: auto; }
.suggestions [role=option] { display: block; width: 100%; min-height: 44px; padding: 8px 12px; text-align: left; overflow-wrap: anywhere; border-radius: 10px; }
.suggestions [role=option]:hover, .suggestions [aria-selected=true] { background: #efefef; }
.dismiss { justify-self: end; padding: 0 12px; min-height: 44px; font-size: 13px; }
.record button:first-child { text-align: left; padding: 6px 0; }
.record button:last-child { color: var(--muted); font-size: 18px; }
.tags { display: flex; flex-wrap: wrap; gap: 8px; }
.tags button { background: #efefef; border-radius: 999px; padding: 6px 12px; font-weight: 700; font-size: 13px; }
</style>

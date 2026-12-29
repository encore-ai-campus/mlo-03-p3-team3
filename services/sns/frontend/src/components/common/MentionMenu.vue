<script setup>
import { nextTick, onUnmounted, ref, useId, watch } from 'vue'
import { discovery, otherName } from '../../api/user'
import { activeMention, insertMention } from './mention'
import UserAvatar from './UserAvatar.vue'

// 입력창(field) 옆에 두면 @를 입력할 때 사람 목록을 띄운다. 입력창의 모양과 제출 동작은 건드리지 않는다.
const props = defineProps({
  field: { type: Object, default: null },
  // 입력창이 화면 아래쪽에 있으면 목록을 위로 띄운다.
  up: Boolean,
})
const text = defineModel({ type: String, required: true })
const id = useId()
const people = ref([])
const active = ref(0)
let found = null
let timer = null
let request = 0

function close() {
  clearTimeout(timer)
  request += 1
  people.value = []
}
function lookup() {
  const el = props.field
  found = activeMention(el.value, el.selectionStart)
  if (!found) return close()
  clearTimeout(timer)
  const current = ++request
  const { query } = found
  timer = setTimeout(async () => {
    // 목록은 입력을 돕는 기능이라, 불러오지 못하면 조용히 닫고 직접 입력하게 둔다.
    const items = await discovery.suggestPeople(query).catch(() => [])
    if (current !== request) return
    people.value = items
    active.value = 0
  }, 250)
}
async function pick(user) {
  const el = props.field
  const next = insertMention(el.value, el.selectionStart, found.start, user.handle)
  close()
  if (el.maxLength >= 0 && next.text.length > el.maxLength) return
  text.value = next.text
  await nextTick()
  el.focus()
  el.setSelectionRange(next.caret, next.caret)
}
function onKeydown(event) {
  if (!people.value.length || event.isComposing) return
  const move = { ArrowDown: 1, ArrowUp: -1 }[event.key]
  if (move) active.value = (active.value + move + people.value.length) % people.value.length
  else if (event.key === 'Enter' || event.key === 'Tab') pick(people.value[active.value])
  else if (event.key === 'Escape') close()
  else return
  // 목록이 열려 있을 때 Enter로 글이 올라가거나 Esc로 창이 닫히지 않게 한다.
  event.preventDefault()
}
// 화살표·클릭으로 커서가 @검색어를 벗어나면 닫는다.
function onSelect() {
  if (people.value.length && activeMention(props.field.value, props.field.selectionStart)?.start !== found.start) close()
}

const listeners = { input: lookup, keydown: onKeydown, keyup: onSelect, click: onSelect, blur: close }
function toggle(el, method) {
  for (const [name, handler] of Object.entries(listeners)) el[method](name, handler)
}
watch(() => props.field, (el, _, onCleanup) => {
  if (!el) return
  toggle(el, 'addEventListener')
  el.setAttribute('aria-autocomplete', 'list')
  onCleanup(() => toggle(el, 'removeEventListener'))
}, { immediate: true })
watch([people, active], ([items, index]) => {
  const el = props.field
  if (!el) return
  if (items.length) {
    el.setAttribute('aria-controls', id)
    el.setAttribute('aria-activedescendant', `${id}-${index}`)
    document.getElementById(`${id}-${index}`)?.scrollIntoView({ block: 'nearest' })
  } else {
    el.removeAttribute('aria-controls')
    el.removeAttribute('aria-activedescendant')
  }
}, { flush: 'post' })
onUnmounted(close)
</script>

<template>
  <span class="sr" role="status">{{ people.length ? `사람 ${people.length}명. 위아래 화살표로 고르고 Enter로 태그하세요.` : '' }}</span>
  <ul v-if="people.length" :id="id" class="menu" :class="{ up }" role="listbox" aria-label="태그할 사람" @mousedown.prevent>
    <li v-for="(user, i) in people" :id="`${id}-${i}`" :key="user.handle" class="row" role="option" :aria-selected="i === active" @mousemove="active = i" @click="pick(user)">
      <UserAvatar :handle="user.handle" :name="user.nickname" :src="user.avatar_url || ''" />
      <span class="who"><b>{{ user.handle }}</b><small v-if="otherName(user)">{{ user.nickname }}</small></span>
    </li>
  </ul>
</template>

<style scoped>
.menu { --size: 32px; list-style: none; margin: 0; padding: 4px; max-height: 232px; overflow: auto; background: white; border: 1px solid var(--line); border-radius: 12px; }
.up { position: absolute; z-index: 3; bottom: calc(100% + 4px); left: 0; width: min(320px, 100%); box-shadow: 0 4px 16px #0002; }
li { min-height: 44px; padding: 4px 8px; border-radius: 8px; cursor: pointer; }
li[aria-selected=true] { background: #f2f2f2; }
.who { display: grid; min-width: 0; line-height: 1.3; }
.who > * { float: none; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
small { color: var(--muted); }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
</style>

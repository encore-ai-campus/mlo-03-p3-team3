<script setup>
import { computed, onUnmounted, ref, watch } from 'vue'
import { findTags } from '../api'
import { addTags } from '../campaign'

const tags = defineModel({ type: Array, required: true })
const emit = defineEmits(['expired'])
const MAX = 20
const text = ref('')
const found = ref([])
const suggested = computed(() => found.value.filter(tag => !tags.value.some(mine => mine.toLowerCase() === tag.toLowerCase())))
let timer
let turn = 0

// 추천은 거들 뿐이라 실패해도 직접 적을 수 있다.
async function find() {
  const mine = ++turn
  try {
    const { items } = await findTags(text.value.trim())
    if (mine === turn) found.value = items
  } catch (err) {
    if (err.status === 401) emit('expired')
    else if (mine === turn) found.value = []
  }
}
find()
watch(text, () => {
  clearTimeout(timer)
  timer = setTimeout(find, 250)
})
onUnmounted(() => clearTimeout(timer))

function add(value) {
  tags.value = addTags(tags.value, value, MAX)
  text.value = ''
}
function enter(event) {
  // 한글을 조합하는 중의 Enter는 글자를 확정하는 키다.
  if (event.isComposing) return
  event.preventDefault()
  add(text.value)
}
</script>
<template>
  <div class="picker">
    <ul v-if="tags.length" class="chips" aria-label="넣은 태그">
      <li v-for="tag in tags" :key="tag"><button type="button" class="on" :aria-label="tag + ' 태그 빼기'" @mousedown.prevent @click="tags = tags.filter(other => other !== tag)">#{{ tag }}<span aria-hidden="true">×</span></button></li>
    </ul>
    <input v-model="text" maxlength="50" enterkeyhint="done" autocomplete="off" aria-label="태그 입력" :placeholder="tags.length < MAX ? '태그를 적고 Enter' : `태그는 ${MAX}개까지 넣을 수 있어요`" :disabled="tags.length >= MAX" @keydown.enter="enter" @blur="add(text)">
    <div v-if="suggested.length && tags.length < MAX" class="chips" role="group" aria-label="추천 태그">
      <button v-for="tag in suggested" :key="tag" type="button" @mousedown.prevent @click="add(tag)">#{{ tag }}</button>
    </div>
    <small>최근 30일 동안 이 태그가 달린 글에 좋아요를 누른 회원에게 보여요.</small>
  </div>
</template>
<style scoped>
.picker { display: grid; gap: 12px; margin-top: 4px; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; }
ul { margin: 0; padding: 0; list-style: none; }
button { display: flex; align-items: center; gap: 6px; min-height: 40px; padding: 0 16px; border: 1px solid var(--line); border-radius: 20px; background: white; cursor: pointer; }
button.on { border-color: var(--blue); background: #eaf1ff; color: var(--blue-dark); font-weight: 700; }
</style>

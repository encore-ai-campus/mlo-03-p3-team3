<script setup>
import { onMounted, onUnmounted, ref } from 'vue'
import { writingTopics } from '../../api/topics'
import { withTopic } from './writingTopics'

const selected = defineModel({ type: Object, default: null })
const props = defineProps({ tags: { type: Array, required: true }, busy: Boolean })
const topics = ref([])
let request
async function refresh() {
  if (document.hidden || props.busy) return
  request?.abort()
  request = new AbortController()
  const { signal } = request
  try {
    const data = await writingTopics(signal)
    if (signal.aborted || props.busy) return
    topics.value = data.items.slice(0, 5)
    if (!topics.value.some(item => item.id === selected.value?.id && item.label === selected.value.label)) {
      selected.value = null
    }
  } catch {
    if (signal.aborted || props.busy) return
    topics.value = []
    selected.value = null
  }
}
onMounted(() => {
  refresh()
  document.addEventListener('visibilitychange', refresh)
})
onUnmounted(() => {
  request?.abort()
  document.removeEventListener('visibilitychange', refresh)
})
</script>

<template>
  <section v-if="topics.length" aria-label="요즘 찾는 주제">
    <b>요즘 찾는 주제</b>
    <div class="topics">
      <button v-for="topic in topics" :key="topic.id" type="button"
        :aria-pressed="selected?.id === topic.id"
        :disabled="busy || (selected?.id !== topic.id && withTopic(tags, topic).length > 5)"
        @click="selected = selected?.id === topic.id ? null : topic">
        {{ topic.label }}
      </button>
    </div>
    <span class="muted">하나를 고르면 태그에 추가돼요. 다시 누르면 취소할 수 있어요.</span>
  </section>
</template>

<style scoped>
section { min-width: 0; font-size: 13px; line-height: 1.5; }
.topics { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0; }
.topics button { min-height: 40px; min-width: 44px; max-width: 100%; padding: 6px 12px; border-radius: 18px; overflow-wrap: anywhere; background: #f1f3f5; }
.topics [aria-pressed=true] { color: white; background: #17479c; }
.topics button:focus-visible { outline: 2px solid #17479c; outline-offset: 2px; }
</style>

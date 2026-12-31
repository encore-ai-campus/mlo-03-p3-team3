<script setup>
import { computed } from 'vue'
import { splitMentions, splitTags } from './mention'

// 본문의 @아이디를 프로필 링크로, 글의 태그로 저장된 #낱말을 검색 링크로 보여 준다. 줄바꿈을 살리는 곳에서도 쓰므로 태그 사이에 공백을 넣지 않는다.
const props = defineProps({ text: { type: String, default: '' }, tags: { type: Array, default: () => [] } })
const parts = computed(() => splitMentions(props.text).flatMap(part => part.handle || !props.tags.length ? [part] : splitTags(part.text, props.tags)))
</script>

<template>
  <template v-for="(part, i) in parts" :key="i"><a v-if="part.handle" class="mention" :href="'#/profile/' + part.handle">{{ part.text }}</a><a v-else-if="part.tag" class="mention" :href="'#/search/' + encodeURIComponent('#' + part.tag)">{{ part.text }}</a><template v-else>{{ part.text }}</template></template>
</template>

<style scoped>
.mention { color: #00376b; }
</style>

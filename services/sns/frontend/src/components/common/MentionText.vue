<script setup>
import { computed } from 'vue'
import { splitMentions } from './mention'

// 본문의 @아이디를 프로필 링크로 보여 준다. 줄바꿈을 살리는 곳에서도 쓰므로 태그 사이에 공백을 넣지 않는다.
const props = defineProps({ text: { type: String, default: '' } })
const parts = computed(() => splitMentions(props.text))
</script>

<template>
  <template v-for="(part, i) in parts" :key="i"><a v-if="part.handle" class="mention" :href="'#/profile/' + part.handle">{{ part.text }}</a><template v-else>{{ part.text }}</template></template>
</template>

<style scoped>
.mention { color: var(--blue); }
</style>

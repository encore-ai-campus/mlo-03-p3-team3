<script setup>
import { computed } from 'vue'
import { splitLinks } from './mention'

// 소개글의 @아이디·#해시태그·웹 주소를 링크로 보여 준다. 줄바꿈을 살리는 곳에서 쓰므로 태그 사이에 공백을 넣지 않는다.
const props = defineProps({ text: { type: String, default: '' } })
const parts = computed(() => splitLinks(props.text))
</script>

<template>
  <template v-for="(part, i) in parts" :key="i"><a v-if="part.href" class="link" :href="part.href" :target="part.external ? '_blank' : null" :rel="part.external ? 'noopener noreferrer nofollow' : null">{{ part.text }}</a><template v-else>{{ part.text }}</template></template>
</template>

<style scoped>
.link { color: var(--blue); }
</style>

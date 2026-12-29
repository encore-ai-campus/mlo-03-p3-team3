<script setup>
import { inject, ref, toRef } from 'vue'
import { useCorrection } from './corrections'

const props = defineProps({ phrase: { type: String, required: true } })
const suggested = inject('searchReformulations', ref([]))
const { candidate, checking, select } = useCorrection(toRef(props, 'phrase'), suggested)
const labels = { typo: '맞춤법 제안', spacing: '띄어쓰기 제안', synonym: '비슷한 표현' }
</script>

<template>
  <div v-if="candidate" role="group" :aria-label="labels[candidate.kind]" class="alternative">
    <b>{{ labels[candidate.kind] }}</b>
    <button class="secondary" type="button" :disabled="checking" @click="select">
      {{ candidate.word }} 검색
    </button>
  </div>
</template>

<style scoped>
.alternative { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: center; }
button { min-height: 44px; max-width: 100%; overflow-wrap: anywhere; white-space: normal; }
button:focus-visible { outline: 2px solid #17479c; outline-offset: 2px; }
</style>

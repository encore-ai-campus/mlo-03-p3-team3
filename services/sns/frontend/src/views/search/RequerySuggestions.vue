<script setup>
import { onBeforeUnmount, toRef, watch } from 'vue'
import { useRequeries } from './requery'

const props = defineProps({ phrase: { type: String, required: true } })
const emit = defineEmits(['candidates'])
const { items, selected, select } = useRequeries(toRef(props, 'phrase'))
watch(items, words => emit('candidates', words), { immediate: true })
onBeforeUnmount(() => emit('candidates', []))
</script>

<template>
  <div v-if="items.length" class="suggest" role="group" aria-label="이 말로 찾아보세요">
    <b>이 말로 찾아보세요</b>
    <button v-for="word in items" :key="word" type="button" class="secondary"
      :disabled="selected" @click="select(word)">{{ word }}</button>
  </div>
</template>

<style scoped>
b { margin-right: auto; }
button { max-width: 100%; white-space: normal; overflow-wrap: anywhere; }
</style>

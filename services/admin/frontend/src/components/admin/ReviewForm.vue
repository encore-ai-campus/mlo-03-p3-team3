<script setup>
import { ref } from 'vue'

// steps: [[key, 이름]], run(key, reason)이 실제 요청을 보낸다. 승인이 아니면 이유가 꼭 있어야 한다.
const props = defineProps({ steps: { type: Array, required: true }, run: { type: Function, required: true } })
const emit = defineEmits(['done'])
const note = ref('')
const error = ref('')
const busy = ref(false)

async function decide(decision, name) {
  if (busy.value) return
  if (decision !== 'approved' && !note.value.trim()) {
    error.value = `${name}하는 이유를 적어 주세요. 광고주에게 그대로 보입니다.`
    return
  }
  busy.value = true
  error.value = ''
  try {
    await props.run(decision, note.value)
    emit('done', name)
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <form class="stack" @submit.prevent>
    <label>광고주에게 보일 이유
      <textarea v-model="note" rows="3" maxlength="300" :placeholder="steps[0][0] === 'approved' ? '반려할 때는 꼭 적어 주세요.' : '중단하는 이유를 적어 주세요.'"></textarea>
    </label>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="tools">
      <button v-for="[key, name] in steps" :key="key" type="button" :class="key === 'approved' ? 'primary' : 'danger'" :disabled="busy" @click="decide(key, name)">{{ name }}</button>
    </div>
  </form>
</template>
<style scoped>
label { display: grid; gap: 6px; font-weight: 500; }
textarea { width: 100%; }
.tools button { flex: 1; }
</style>

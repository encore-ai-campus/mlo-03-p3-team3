<script setup>
import { ref, watch } from 'vue'

// steps: [[key, 이름]], run(key, reason)이 실제 요청을 보낸다. 되돌리기 어려운 조치라 한 번 더 묻는다.
const props = defineProps({
  steps: { type: Array, required: true }, run: { type: Function, required: true },
  danger: { type: Array, default: () => [] },
})
const emit = defineEmits(['done'])
const reason = ref('')
const picked = ref(null)
const error = ref('')
const busy = ref(false)
watch(reason, () => { picked.value = null })

async function choose(step) {
  if (busy.value) return
  error.value = ''
  if (!reason.value.trim()) { error.value = '사유를 적어 주세요. 감사 기록에 남습니다.'; return }
  if (picked.value !== step) { picked.value = step; return }
  busy.value = true
  try {
    await props.run(step[0], reason.value.trim())
    emit('done', step[1] + ' 처리를 완료했습니다.')
  } catch (err) {
    error.value = err.message
    picked.value = null
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <form class="stack" @submit.prevent>
    <label>사유
      <textarea v-model="reason" rows="2" maxlength="500" :disabled="busy" placeholder="감사 기록에 남길 사유"></textarea>
    </label>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="picked" role="status">{{ picked[1] }} 처리를 진행할까요?</p>
    <div class="tools">
      <template v-if="picked">
        <button type="button" :class="danger.includes(picked[0]) ? 'danger' : 'primary'" :disabled="busy" @click="choose(picked)">{{ picked[1] }} 확정</button>
        <button type="button" :disabled="busy" @click="picked = null">취소</button>
      </template>
      <template v-else>
        <button v-for="step in steps" :key="step[0]" type="button" @click="choose(step)">{{ step[1] }}</button>
      </template>
    </div>
  </form>
</template>
<style scoped>
textarea { display: block; width: 100%; margin-top: 6px; }
</style>

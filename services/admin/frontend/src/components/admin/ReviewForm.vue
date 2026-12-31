<script setup>
import { nextTick, ref } from 'vue'
import { useSubmit } from '../../api/admin/submit'

// steps: [[key, 이름]], run(key, reason)이 실제 요청을 보낸다. 승인은 바로 보내고,
// 반려나 중단은 이유 칸을 먼저 열어 광고주에게 보일 이유를 받은 뒤에 보낸다.
const props = defineProps({ steps: { type: Array, required: true }, run: { type: Function, required: true } })
const emit = defineEmits(['done'])
const note = ref('')
const asking = ref(null)
const box = ref(null)
const { busy, error, submit } = useSubmit()

const send = (decision, name) => submit(async () => {
  await props.run(decision, note.value)
  emit('done', name)
})
async function decide(step) {
  if (busy.value) return
  error.value = ''
  if (step[0] === 'approved') return send(...step)
  asking.value = step
  await nextTick()
  box.value?.focus()
}
function confirm() {
  if (!note.value.trim()) {
    error.value = `${asking.value[1]}하는 이유를 적어 주세요. 광고주에게 그대로 보입니다.`
    return
  }
  send(...asking.value)
}
</script>
<template>
  <form class="review" @submit.prevent>
    <template v-if="asking">
      <label>{{ asking[1] }}하는 이유 <small>광고주에게 그대로 보입니다.</small>
        <textarea ref="box" v-model="note" rows="3" maxlength="300" :disabled="busy"></textarea>
      </label>
      <p v-if="error" role="alert">{{ error }}</p>
      <div class="tools">
        <button type="button" class="danger" :disabled="busy" @click="confirm">{{ asking[1] }} 확정</button>
        <button type="button" :disabled="busy" @click="asking = null; error = ''">취소</button>
      </div>
    </template>
    <template v-else>
      <p v-if="error" role="alert">{{ error }}</p>
      <div class="tools">
        <button v-for="step in steps" :key="step[0]" type="button" :class="step[0] === 'approved' ? 'primary' : 'refuse'" :disabled="busy" @click="decide(step)">{{ step[1] }}</button>
      </div>
    </template>
  </form>
</template>
<style scoped>
.review { display: grid; gap: 10px; }
label { display: grid; gap: 6px; font-weight: 500; }
label small { font-weight: 400; }
textarea { width: 100%; }
.tools button { min-width: 96px; }
.tools .primary { flex: 1; }
/* 반려는 승인보다 눈에 덜 띄게 둔다. */
.refuse { color: #c51c37; border-color: #e7b3bc; }
.refuse:hover { background: #fdf0f2; }
</style>

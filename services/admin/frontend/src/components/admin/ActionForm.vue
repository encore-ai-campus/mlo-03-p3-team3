<script setup>
import { computed, ref, watch } from 'vue'
import { api } from '../../api/admin/session'
import { label } from '../../views/admin/format'

const props = defineProps({ target:String, id:Number, action:String, incident:Number })
const emit = defineEmits(['changed'])
const reason = ref('')
const days = ref(1)
const error = ref('')
const busy = ref(false)
const confirm = ref(false)
const destructive = computed(() => ['suspend','hide'].includes(props.action))
let attempt
watch([reason, days, () => props.action], () => {
  confirm.value = false
  attempt = null
  error.value = ''
})
async function submit() {
  if (busy.value || !reason.value.trim()) return
  if (!confirm.value) { confirm.value = true; return }
  busy.value = true
  error.value = ''
  try {
    const body = {target_type:props.target, target_id:props.id,
      action_type:props.action, reason:reason.value.trim()}
    if (props.action === 'suspend') body.expires_at = new Date(Date.now()+days.value*86400000).toISOString()
    if (props.incident) body.incident_id = props.incident
    attempt ??= {method:'POST', key:crypto.randomUUID(), body}
    await api('admin/actions', attempt)
    emit('changed', label(props.action) + ' 처리를 완료했습니다.')
  } catch (err) {
    error.value = err.message
  } finally { busy.value = false }
}
</script>
<template>
  <form class="stack" @submit.prevent="submit">
    <label v-if="action==='suspend'">정지 기간
      <select v-model.number="days" :disabled="busy">
        <option v-for="d in [1,3,7,14,30]" :key="d" :value="d">{{ d }}일</option>
      </select>
    </label>
    <label>{{ label(action) }} 사유
      <textarea v-model="reason" :disabled="busy" required rows="2" maxlength="500" placeholder="검토 결과와 사유를 남겨 주세요"></textarea>
    </label>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="confirm">이 조치는 운영 기록에 남습니다. 진행할까요?</p>
    <div class="tools">
      <button :class="destructive ? 'danger' : 'primary'" :disabled="busy || !reason.trim()">
        {{ busy ? '처리 중…' : label(action) + (confirm ? ' 확정' : ' 요청') }}
      </button>
      <button v-if="confirm" type="button" :disabled="busy" @click="confirm=false">취소</button>
    </div>
  </form>
</template>
<style scoped>
textarea {display:block;width:100%;margin-top:6px}
select {margin-left:8px}
</style>

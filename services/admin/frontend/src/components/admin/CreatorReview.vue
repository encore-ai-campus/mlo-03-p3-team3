<script setup>
import { ref, watch } from 'vue'
import { reviewCreator } from '../../api/admin/creators'
import { decisions, weekRange } from '../../views/admin/creators'

// 보상 후보 승인·보류(CRG-F3). 기록만 남기고 보상은 하지 않는다. 확인 대화상자를 거쳐야 보낸다.
const props = defineProps({
  authorId: { type: Number, required: true }, name: { type: String, required: true },
  week: { type: String, required: true }, final: Boolean,
})
const emit = defineEmits(['done'])
const note = ref('')
const picked = ref('')
const error = ref('')
const busy = ref(false)
const dialog = ref(null)
let attempt
watch([note, () => props.week, () => props.authorId], () => { attempt = null; error.value = '' })

function choose(decision) {
  error.value = ''
  if (decision === 'held' && !note.value.trim()) { error.value = '보류하는 이유를 적어 주세요. 감사 기록에 남습니다.'; return }
  if (picked.value !== decision) attempt = null
  picked.value = decision
  dialog.value?.showModal()
}
function close() {
  if (busy.value) return
  dialog.value?.close()
  picked.value = ''
}
async function confirm() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    // 같은 결정을 다시 보내면 같은 키를 써서 한 번만 기록되게 한다.
    attempt ??= { key: crypto.randomUUID(), body: { week_start: props.week, decision: picked.value, note: note.value.trim() } }
    await reviewCreator(props.authorId, attempt.body, attempt.key)
    const name = decisions[attempt.body.decision]
    attempt = null
    note.value = ''
    busy.value = false
    close()
    emit('done', name + ' 결정을 기록했습니다.')
  } catch (err) {
    error.value = err.message
  } finally { busy.value = false }
}
</script>
<template>
  <form class="stack" @submit.prevent>
    <label>심사 메모
      <textarea v-model="note" rows="3" maxlength="500" :disabled="busy" placeholder="보류할 때는 꼭 적어 주세요. 연락처나 개인정보는 적지 마세요."></textarea>
    </label>
    <small>승인·보류는 기록만 남깁니다. 보상은 자동으로 지급되지 않습니다.</small>
    <p v-if="error && !picked" role="alert">{{ error }}</p>
    <div class="tools">
      <button type="button" class="primary" :disabled="busy" @click="choose('approved')">승인</button>
      <button type="button" :disabled="busy" @click="choose('held')">보류</button>
    </div>
    <dialog ref="dialog" aria-labelledby="review-title" @cancel.prevent="close">
      <div class="stack">
        <h2 id="review-title">{{ decisions[picked] }} 결정을 기록할까요?</h2>
        <p>{{ name }} · {{ weekRange(week) }} 주</p>
        <p v-if="!final" class="tag warn">잠정 주입니다. 확정되면 지표가 바뀔 수 있습니다.</p>
        <p class="muted">{{ note.trim() || '메모 없음' }}</p>
        <small>결정은 감사 기록에 남고 고칠 수 없습니다. 바꾸려면 새 결정을 남기세요. 보상은 자동으로 지급되지 않습니다.</small>
        <p v-if="error" role="alert">{{ error }}</p>
        <div class="tools">
          <button type="button" class="primary" :disabled="busy" @click="confirm">{{ busy ? '기록 중…' : decisions[picked] + ' 확정' }}</button>
          <button type="button" :disabled="busy" @click="close">취소</button>
        </div>
      </div>
    </dialog>
  </form>
</template>
<style scoped>
label { display: grid; gap: 6px; font-weight: 500; }
textarea { width: 100%; }
.tools button { flex: 1; }
dialog { border: 1px solid var(--line); border-radius: 14px; padding: 20px; width: min(440px, calc(100vw - 32px)); color: inherit; box-shadow: 0 12px 32px #11182738; overflow-wrap: anywhere; }
dialog::backdrop { background: #11182760; }
</style>

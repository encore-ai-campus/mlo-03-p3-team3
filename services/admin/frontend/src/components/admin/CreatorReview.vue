<script setup>
import { ref } from 'vue'
import { pendingReview, submitReview } from '../../api/admin/creators'
import { checkLabel, decisions, weekRange } from '../../views/admin/creators'

const props = defineProps({
  authorId: { type: String, required: true }, name: { type: String, required: true },
  week: { type: String, required: true }, current: { type: Object, default: null },
  warnings: { type: Array, default: () => [] },
})
const emit = defineEmits(['done', 'conflict'])
const pending = ref(pendingReview(props.authorId, props.week))
const note = ref(pending.value?.body.note ?? '')
const picked = ref(null)
const error = ref('')
const busy = ref(false)
const dialog = ref(null)
const memo = ref(null)

function choose(decision) {
  error.value = ''
  if (decision === 'held' && !note.value.trim()) {
    error.value = '보류하는 이유를 적어 주세요.'
    memo.value?.focus()
    return
  }
  picked.value = {
    week_start: props.week, decision, note: note.value.trim(),
    expected_publication_id: props.current.publication_id,
    expected_review_id: props.current.latest_review_id,
  }
  dialog.value?.showModal()
}
function close() {
  if (busy.value) return
  dialog.value?.close()
  picked.value = null
}
async function confirm(body, key) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await submitReview(props.authorId, body, key ? () => key : undefined)
    pending.value = null
    note.value = ''
    busy.value = false
    close()
    emit('done', decisions[body.decision] + ' 결정을 기록했습니다.')
  } catch (err) {
    pending.value = pendingReview(props.authorId, props.week)
    busy.value = false
    close()
    error.value = pending.value ? '심사 결과를 확인하지 못했습니다. 같은 요청으로 결과를 확인해 주세요.' : err.message
    if (err.status === 409 || err.status === 404) emit('conflict')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <form v-if="current?.is_final || pending || error" class="stack" @submit.prevent>
    <template v-if="pending">
      <p>결과 확인 대기 · {{ decisions[pending.body.decision] }}</p>
      <button type="button" :disabled="busy" @click="confirm(pending.body, pending.key)">같은 요청으로 결과 확인</button>
    </template>
    <template v-else-if="current?.is_final">
      <label>심사 메모
        <textarea ref="memo" v-model="note" rows="3" maxlength="500" :disabled="busy"
          placeholder="보류할 때는 꼭 적어 주세요. 연락처나 개인정보는 적지 마세요." @input="error = ''"></textarea>
      </label>
      <small>보상은 수동으로 지급합니다.</small>
      <div class="tools">
        <button type="button" class="primary" :disabled="busy" @click="choose('approved')">승인</button>
        <button type="button" :disabled="busy" @click="choose('held')">보류</button>
      </div>
    </template>
    <p v-if="error" role="alert">{{ error }}</p>
    <dialog ref="dialog" aria-labelledby="review-title" @cancel.prevent="close">
      <div v-if="picked" class="stack">
        <h2 id="review-title">{{ decisions[picked.decision] }} 결정을 기록할까요?</h2>
        <p>{{ name }} · {{ weekRange(week) }} 주</p>
        <p v-if="warnings.length" class="tag warn">데이터 품질 경고 · {{ warnings.map(checkLabel).join(', ') }}</p>
        <p class="muted">{{ picked.note || '메모 없음' }}</p>
        <small>결정을 바꾸려면 새 결정을 기록하세요. 메모는 심사 이력에 남습니다.</small>
        <div class="tools">
          <button type="button" class="primary" :disabled="busy" @click="confirm(picked)">{{ busy ? '기록 중…' : decisions[picked.decision] + ' 확정' }}</button>
          <button type="button" autofocus :disabled="busy" @click="close">취소</button>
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

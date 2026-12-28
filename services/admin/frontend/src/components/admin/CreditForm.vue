<script setup>
import { ref, watch } from 'vue'
import { api } from '../../api/admin/session'
import { won } from '../../views/admin/ads'

const props = defineProps({ advertiserId: { type: Number, required: true } })
const emit = defineEmits(['done'])
const amount = ref(null)
const reason = ref('')
const error = ref('')
const busy = ref(false)
// 같은 내용을 다시 보내도 한 번만 지급되도록 내용이 바뀔 때만 새 키를 만든다.
let key = crypto.randomUUID()
watch([amount, reason], () => { key = crypto.randomUUID() })

async function give() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const row = await api('admin/ads/billing/adjustments', {
      method: 'POST', key, body: { type: 'VIRTUAL_CREDIT', advertiser_id: props.advertiserId, amount: amount.value, reason: reason.value },
    })
    emit('done', `${won(row.amount)}을 지급했습니다. 잔액은 ${won(row.balance_after)}입니다.`)
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <form class="stack" @submit.prevent="give">
    <h3>가상 크레딧 지급</h3>
    <label>금액(원)<input v-model.number="amount" type="number" inputmode="numeric" min="1" max="1000000000" required></label>
    <label>사유<input v-model.trim="reason" maxlength="500" required placeholder="감사 기록에 남길 사유"></label>
    <p v-if="error" role="alert">{{ error }}</p>
    <button class="primary" :disabled="busy">지급</button>
  </form>
</template>
<style scoped>
label { display: grid; gap: 6px; font-weight: 500; }
input { width: 100%; }
</style>

<script setup>
import {ref} from 'vue'
import {api} from '../../api/admin/session'
import {label} from '../../views/admin/format'
const props=defineProps({item:Object})
const emit=defineEmits(['done'])
const note=ref(''), error=ref(''),busy=ref(false), status=ref('')
async function decide(){
  if(busy.value||!note.value.trim()||!status.value)return
  busy.value=true
  try {
    await api('admin/appeals/'+props.item.id,{method:'PATCH',body:{status:status.value,decision_note:note.value}})
    emit('done','재심 결과를 저장했습니다.')
  } catch(e){error.value=e.message} finally {busy.value=false}
}
</script>
<template>
  <h3>{{ label(item.action) }} · {{ label(item.target_type) }} #{{ item.target_id }}</h3>
  <p>원조치 사유 · {{ item.original }}</p><p>이의제기 · {{ item.reason }}</p>
  <p v-if="item.decision_note">결정 사유 · {{ item.decision_note }}</p>
  <small v-else-if="!item.can_review">신청자 및 원조치 담당자와 다른 운영자가 검토해야 합니다.</small>
  <form v-else class="stack" @submit.prevent="decide">
    <select v-model="status" aria-label="재심 결과" required><option value="">결과 선택</option>
      <option value="upheld">조치 유지</option><option value="reversed">조치 취소 및 복원</option>
    </select>
    <textarea v-model="note" aria-label="결정 사유" placeholder="신청자에게 안내할 결정 사유" required maxlength="500"></textarea>
    <p v-if="error" role="alert">{{ error }}</p>
    <button class="primary" :disabled="busy || !note.trim() || !status">재심 결과 확정</button>
  </form>
</template>

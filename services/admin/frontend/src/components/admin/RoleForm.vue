<script setup>
import {ref} from 'vue'
import {api} from '../../api/admin/session'
import {label} from '../../views/admin/format'
const props=defineProps({item:{type:Object,required:true}})
const emit=defineEmits(['changed'])
const role=ref(props.item.role)
const reason=ref('')
const error=ref('')
const busy=ref(false)
async function save(){
  if(!window.confirm('@'+props.item.handle+' · '+label(props.item.role)+' → '+label(role.value)+' 변경 후 기존 로그인은 만료됩니다. 변경할까요?')) return
  busy.value=true
  error.value=''
  try {
    await api('admin/users/'+encodeURIComponent(props.item.handle)+'/role',{method:'PATCH',
      body:{expected:props.item.role,role:role.value,reason:reason.value}})
    emit('changed','역할을 변경하고 해당 계정의 세션을 만료했습니다.')
  } catch(e){ error.value=e.message }
  finally{busy.value=false}
}
</script>
<template>
  <details><summary>운영 권한 변경</summary>
    <form class="stack" @submit.prevent="save">
      <select v-model="role" aria-label="새 역할">
        <option v-for="key in ['member','operator','analyst']" :key="key" :value="key">{{ label(key) }}</option>
      </select>
      <textarea v-model.trim="reason" placeholder="권한 변경 사유" aria-label="권한 변경 사유" maxlength="500" required />
      <p v-if="error" role="alert">{{ error }}</p>
      <button :disabled="busy || item.role===role || !reason">역할 변경</button>
    </form>
  </details>
</template>

<script setup>
import { ref } from 'vue'
import { ads } from '../../api/user'
import UserIcon from '../../components/common/UserIcon.vue'

const props = defineProps({ creativeId: { type: Number, required: true }, reported: Boolean })
const emit = defineEmits(['undo'])
const busy = ref(false)
const error = ref('')

async function undo() {
  busy.value = true
  error.value = ''
  try {
    await ads.hide(props.creativeId, false)
    emit('undo')
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <div class="notice" role="status">
    <UserIcon name="hide" />
    <span>
      <b>이 광고를 숨겼어요</b>
      <span v-if="error" class="danger">{{ error }}</span>
      <span v-else class="muted">{{ reported ? '신고 결과는 설정의 신고 내역에서 볼 수 있어요.' : '이 광고는 다시 보이지 않아요.' }}</span>
    </span>
    <button :disabled="busy" @click="undo">되돌리기</button>
  </div>
</template>
<style scoped>
.notice { display: flex; align-items: center; gap: 14px; padding: 16px 20px; border-radius: 12px; background: #f5f5f5; }
.notice > span { flex: 1; min-width: 0; display: grid; }
.notice .muted { font-size: 14px; }
.notice svg { flex: none; }
.notice button { flex: none; min-height: 40px; padding: 0 14px; border: 1px solid var(--line); border-radius: 8px; background: white; font-weight: 700; }
</style>

<script setup>
import { ref } from 'vue'
import UserIcon from '../../components/common/UserIcon.vue'

// 숨긴 광고나 게시물의 자리에 남는 안내
const props = defineProps({
  title: { type: String, required: true },
  note: { type: String, required: true },
  restore: { type: Function, required: true },
})
const emit = defineEmits(['undo'])
const busy = ref(false)
const error = ref('')

async function undo() {
  busy.value = true
  error.value = ''
  try {
    await props.restore()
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
      <b>{{ title }}</b>
      <span v-if="error" class="danger">{{ error }}</span>
      <span v-else class="muted">{{ note }}</span>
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

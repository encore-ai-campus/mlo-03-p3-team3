<script setup>
import { onMounted, ref } from 'vue'

// 폼을 담는 창. save가 실패하면 닫지 않고 이유를 보여 준다.
const props = defineProps({ title: { type: String, required: true }, note: { type: String, default: '' }, blocked: { type: Boolean, default: false }, save: { type: Function, required: true } })
const emit = defineEmits(['close', 'expired'])
const dialog = ref(null)
const busy = ref(false)
const error = ref('')

onMounted(() => dialog.value.showModal())
async function submit() {
  busy.value = true
  error.value = ''
  try {
    await props.save()
    dialog.value.close()
  } catch (err) {
    if (err.status === 401) emit('expired')
    else error.value = err.message
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <dialog ref="dialog" :aria-label="title" @close="emit('close')">
    <form @submit.prevent="submit">
      <h2>{{ title }}</h2>
      <p v-if="note" class="sub">{{ note }}</p>
      <slot />
      <p v-if="error" class="alert" role="alert">{{ error }}</p>
      <div class="buttons"><button type="button" class="btn" @click="dialog.close()">취소</button><button class="btn pri" :disabled="busy || blocked">{{ busy ? '저장하는 중…' : '저장' }}</button></div>
    </form>
  </dialog>
</template>
<style scoped>
dialog { width: min(520px, calc(100% - 32px)); max-height: calc(100dvh - 32px); padding: 24px; border: 0; border-radius: 14px; }
dialog::backdrop { background: rgb(0 0 0 / .55); }
form { display: grid; gap: 18px; }
h2 { font-size: 18px; }
h2 + .sub { margin-top: -12px; }
.buttons { display: flex; justify-content: flex-end; gap: 8px; }
</style>

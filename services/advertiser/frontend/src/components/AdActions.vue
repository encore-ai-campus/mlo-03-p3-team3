<script setup>
import { ref } from 'vue'
import { changeState } from '../api'
import { actionsFor } from '../campaign'
import { useTask } from '../task'

const props = defineProps({ item: { type: Object, required: true } })
const emit = defineEmits(['changed', 'failed', 'expired'])
const DONE = { pause: ['광고를 멈췄어요', '끝나는 날은 그대로예요.'], resume: ['광고를 다시 시작했어요'], end: ['광고를 끝냈어요'] }
const { busy, run: send } = useTask(emit, err => emit('failed', err.message))
const dialog = ref(null)

const run = step => send(async () => emit('changed', await changeState(props.item.id, step), ...DONE[step]))
function confirmEnd() {
  dialog.value.close()
  run('end')
}
</script>
<template>
  <div class="row">
    <button v-for="[step, label] in actionsFor(item.state)" :key="step" class="btn" :class="{ bad: step === 'end' }" :disabled="busy" @click="step === 'end' ? dialog.showModal() : run(step)">{{ label }}</button>
    <dialog ref="dialog" :aria-label="item.name + ' 끝내기'">
      <h2>이 광고를 끝낼까요?</h2>
      <p class="sub">끝낸 광고는 다시 시작할 수 없어요. 잠깐 쉬려면 멈추기를 쓰세요.</p>
      <div><button class="btn" @click="dialog.close()">취소</button><button class="btn bad fill" @click="confirmEnd">광고 끝내기</button></div>
    </dialog>
  </div>
</template>
<style scoped>
.row { display: flex; gap: 8px; }
dialog { width: min(400px, calc(100% - 32px)); padding: 24px; border: 0; border-radius: 14px; }
dialog::backdrop { background: rgb(0 0 0 / .55); }
dialog .sub { margin: 8px 0 20px; }
dialog div { display: flex; justify-content: flex-end; gap: 8px; }
</style>

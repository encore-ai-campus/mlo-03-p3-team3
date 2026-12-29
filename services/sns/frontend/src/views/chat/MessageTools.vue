<script setup>
import { computed, nextTick, onUnmounted, ref } from 'vue'
import UserIcon from '../../components/common/UserIcon.vue'
import { REACTIONS, messageActions, sentAt } from './message'

const props = defineProps({ message: { type: Object, required: true }, mine: Boolean, pending: Boolean })
const emit = defineEmits(['copy', 'edit', 'unsend', 'react', 'reply'])
const open = ref('')
const below = ref(false)
const root = ref(null)
const popover = ref(null)
const actions = computed(() => messageActions(props.message, props.mine))

function toggle(kind) {
  if (open.value === kind) return close()
  open.value = kind
  below.value = false
  document.addEventListener('pointerdown', closeOutside)
  nextTick(() => {
    // 대화 맨 위 메시지는 위에 자리가 없으므로 아래로 연다. 열리는 동안 크기가 변하므로 offsetHeight로 잰다.
    const box = popover.value
    const top = root.value?.closest('[role=log]')?.getBoundingClientRect().top ?? 0
    below.value = !!box && box.offsetParent.getBoundingClientRect().top - box.offsetHeight - 8 < top
    nextTick(() => {
      popover.value?.querySelector('button')?.focus({ preventScroll: true })
      popover.value?.scrollIntoView({ block: 'nearest' })
    })
  })
}
function close(refocus = true) {
  document.removeEventListener('pointerdown', closeOutside)
  const kind = open.value
  open.value = ''
  if (refocus && kind) nextTick(() => root.value?.querySelector(`[data-open="${kind}"]`)?.focus({ preventScroll: true }))
}
function closeOutside(event) {
  if (!root.value?.contains(event.target)) close(false)
}
function leave(event) {
  if (event.relatedTarget && !root.value.contains(event.relatedTarget)) close(false)
}
function pick(name, value) {
  // 수정은 입력칸으로 포커스가 옮겨 가므로 버튼으로 되돌리지 않는다.
  close(name !== 'edit')
  emit(name, value)
}
onUnmounted(() => document.removeEventListener('pointerdown', closeOutside))
</script>

<template>
  <div ref="root" class="tools" :class="{ mine, open }" @focusout="leave" @keydown.esc="open && ($event.stopPropagation(), $event.preventDefault(), close())">
    <button type="button" aria-label="공감" title="공감" data-open="react" :aria-expanded="open === 'react'" @click="toggle('react')"><UserIcon name="smile" /></button>
    <button type="button" aria-label="답장" title="답장" data-open="reply" @click="close(false); emit('reply')"><UserIcon name="reply" /></button>
    <button v-if="actions.length" type="button" aria-label="메시지 옵션" title="더 보기" data-open="menu" :aria-expanded="open === 'menu'" @click="toggle('menu')"><UserIcon name="more" /></button>
    <div v-if="open === 'react'" ref="popover" class="popover bar" :class="{ below }" role="group" aria-label="공감 고르기">
      <button v-for="(reaction, key) in REACTIONS" :key="key" type="button" :aria-label="reaction.label + ' 공감'"
        :aria-pressed="message.my_reaction === key" :disabled="pending" @click="pick('react', key)">{{ reaction.symbol }}</button>
    </div>
    <div v-else-if="open === 'menu'" ref="popover" class="popover menu" :class="{ below }" role="group" aria-label="메시지 옵션">
      <small>{{ sentAt(message.created_at) }}</small>
      <button v-for="action in actions" :key="action.id" type="button" :class="{ danger: action.id === 'unsend' }"
        :disabled="pending" @click="pick(action.id)">{{ action.label }}<UserIcon :name="action.icon" /></button>
    </div>
  </div>
</template>

<style scoped>
.tools { position: relative; display: flex; flex: none; align-self: center; opacity: 0; }
.tools.mine { flex-direction: row-reverse; }
.tools:focus-within, .tools.open { opacity: 1; }
.tools > button { width: 32px; height: 32px; min-width: 32px; min-height: 32px; border-radius: 50%; }
.tools > button[aria-expanded=true] { background: #efefef; }
.tools > button svg { width: 20px; height: 20px; }
.tools > button[data-open=menu] svg { stroke-width: 3; }
.popover { position: absolute; z-index: 1; bottom: calc(100% + 8px); left: 0; background: white; box-shadow: 0 4px 20px rgb(0 0 0 / .16); transform-origin: bottom left; animation: pop .15s var(--ease-out); }
.popover.below { top: calc(100% + 8px); bottom: auto; transform-origin: top left; }
.mine .popover { left: auto; right: 0; transform-origin: bottom right; }
.mine .popover.below { transform-origin: top right; }
@keyframes pop { from { opacity: 0; transform: scale(.95); } }
.tools:has(.bar) { position: static; }
.tools .bar { width: max-content; max-width: 100%; display: flex; flex-wrap: wrap; justify-content: center; gap: 4px; padding: 6px 10px; border-radius: 32px; }
.bar button { width: 44px; height: 44px; border-radius: 50%; font: 28px/1 'Apple Color Emoji', 'Segoe UI Emoji', 'Noto Color Emoji', sans-serif; }
.bar button[aria-pressed=true] { background: #efefef; }
.menu { width: 200px; padding: 0 0 8px; border-radius: 16px; }
.menu small { display: block; padding: 12px 16px; margin-bottom: 8px; border-bottom: 1px solid #efefef; color: var(--muted); }
.menu button { display: flex; align-items: center; justify-content: space-between; width: 100%; min-height: 44px; padding: 0 16px; text-align: left; }
.menu svg { width: 20px; height: 20px; }
@media (hover: hover) and (pointer: fine) {
  .bar button { transition: transform .15s var(--ease-out); }
  .bar button:hover { transform: scale(1.15); opacity: 1; }
  .menu button:hover, .tools > button:hover { background: #f5f5f5; opacity: 1; }
}
/* 좁은 화면에서는 말풍선 줄을 기준으로 띄워 화면 밖으로 나가지 않게 한다. */
@media(max-width: 720px) {
  .tools { position: static; }
  .popover.menu { left: 38px; }
}
@media (prefers-reduced-motion: reduce) {
  .popover { animation: none; }
  .bar button { transition: none; }
}
</style>

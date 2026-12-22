<script setup>
defineProps({ name: { type: String, required: true } })
const paths = {
  home: 'M3 10.5 12 3l9 7.5V21h-6v-6H9v6H3z',
  search: 'M18 11a7 7 0 1 1-14 0 7 7 0 0 1 14 0z M20 20l-3.5-3.5',
  create: 'M8 3h8a5 5 0 0 1 5 5v8a5 5 0 0 1-5 5H8a5 5 0 0 1-5-5V8a5 5 0 0 1 5-5z',
  safety: 'M12 3 4 6v6c0 4.5 3.4 8 8 9 4.6-1 8-4.5 8-9V6z',
  messages: 'M21 12a8 8 0 0 1-11.8 7L4 20l1.2-4.4A8 8 0 1 1 21 12z',
  send: 'M3 3l18 3-8 15-3-9z M10 12L21 6',
  settings: 'M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0 M19 12a7 7 0 0 0-.1-1.2l2-1.6-2-3.4-2.4.9a7 7 0 0 0-2-1.2L14 3h-4l-.5 2.5a7 7 0 0 0-2 1.2l-2.4-.9-2 3.4 2 1.6a7 7 0 0 0 0 2.4l-2 1.6 2 3.4 2.4-.9a7 7 0 0 0 2 1.2L10 21h4l.5-2.5a7 7 0 0 0 2-1.2l2.4.9 2-3.4-2-1.6c.1-.4.1-.8.1-1.2z',
  compose: 'M12 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13q2 0 2-2v-7 M9 15l1-4 9-9 3 3-9 9z',
  info: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M12 11v6M12 7v.4',
  back: 'M20 12H4m7-7-7 7 7 7',
  grid: 'M3 3h18v18H3z M9 3v18M15 3v18M3 9h18M3 15h18',
  heart: 'M12 21 3 12C-2 4 7 0 12 6 17 0 26 4 21 12Z',
  alerts: 'M12 20.5s-8-4.6-8-10.5A4.5 4.5 0 0 1 12 7a4.5 4.5 0 0 1 8 3c0 5.9-8 10.5-8 10.5z',
  photo: 'M3 5h18v14H3z M3 16l5-5 4 4 3-3 6 6 M16 9.5a1.5 1.5 0 1 1-3 0 1.5 1.5 0 1 1 3 0',
  comment: 'M21 12a9 9 0 1 0-5 8l5 1-1-5q1-2 1-4z',
  saved: 'M5 3h14v18l-7-5-7 5z',
}
// 아이콘 안쪽 무늬. 선택돼 몸통이 검게 채워지면 흰색으로 바꿔 모양이 남게 한다.
const marks = { create: 'M12 8v8M8 12h8', safety: 'M9 12l2 2 4-4' }
</script>
<template>
  <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true">
    <path :d="paths[name]" />
    <path v-if="marks[name]" class="mark" :d="marks[name]" />
  </svg>
</template>

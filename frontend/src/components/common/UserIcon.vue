<script setup>
defineProps({ name: { type: String, required: true } })
const paths = {
  home: 'M3 10.5 12 3l9 7.5V21h-6v-6H9v6H3z',
  search: 'M18 11a7 7 0 1 1-14 0 7 7 0 0 1 14 0z M20 20l-4-4',
  create: 'M8 3h8q5 0 5 5v8q0 5-5 5H8q-5 0-5-5V8q0-5 5-5 M12 8v8M8 12h8',
  safety: 'M12 3 4 6v6c0 4.5 3.4 8 8 9 4.6-1 8-4.5 8-9V6z M9 12l2 2 4-4',
  messages: 'M3 3l18 3-8 15-3-9z M10 12L21 6',
  settings: 'M10 2h4l.7 2.6 2 .9 2.4-1.1 2.5 3.9-2 1.8v3.8l2 1.8-2.5 3.9-2.4-1.1-2 .9L14 22h-4l-.7-2.6-2-.9-2.4 1.1-2.5-3.9 2-1.8v-3.8l-2-1.8 2.5-3.9 2.4 1.1 2-.9z M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  compose: 'M12 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13q2 0 2-2v-7 M9 15l1-4 9-9 3 3-9 9z',
  info: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M12 11v6M12 7v.4',
  back: 'M20 12H4m7-7-7 7 7 7',
  grid: 'M3 3h18v18H3z M9 3v18M15 3v18M3 9h18M3 15h18',
  heart: 'M12 21 3 12C-2 4 7 0 12 6 17 0 26 4 21 12Z',
  comment: 'M21 12a9 9 0 1 0-5 8l5 1-1-5q1-2 1-4z',
  saved: 'M5 3h14v18l-7-5-7 5z',
}
</script>
<template>
  <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true">
    <path :d="paths[name]" />
  </svg>
</template>

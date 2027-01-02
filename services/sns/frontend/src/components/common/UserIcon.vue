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
  info: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0',
  close: 'M6 6l12 12M18 6 6 18',
  back: 'M20 12H4m7-7-7 7 7 7',
  grid: 'M3 3h18v18H3z M9 3v18M15 3v18M3 9h18M3 15h18',
  heart: 'M12 21 3 12C-2 4 7 0 12 6 17 0 26 4 21 12Z',
  alerts: 'M12 20.5s-8-4.6-8-10.5A4.5 4.5 0 0 1 12 7a4.5 4.5 0 0 1 8 3c0 5.9-8 10.5-8 10.5z',
  photo: 'M22 11l-1.296-1.296a2.4 2.4 0 0 0-3.408 0L11 16 M4 8a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2 M14 7a1 1 0 1 1-2 0 1 1 0 0 1 2 0z M10 2h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H10a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z',
  more: 'M12 5h.01M12 12h.01M12 19h.01',
  copy: 'M10 8h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H10a2 2 0 0 1-2-2V10a2 2 0 0 1 2-2z M4 16a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2',
  reply: 'M9 7l-5 5 5 5 M4 12h10a6 6 0 0 1 6 6v1',
  unsend: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0z M10 8l-3 3 3 3 M7 11h6.5a2.5 2.5 0 0 1 0 5H12',
  smile: 'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0z M8 10h.01 M16 10h.01 M8 14a4 4 0 0 0 8 0',
  comment: 'M21 12a9 9 0 1 0-5 8l5 1-1-5q1-2 1-4z',
  saved: 'M5 3h14v18l-7-5-7 5z',
  repost: 'M2 7.5l3-3 3 3 M12.5 20H8a3 3 0 0 1-3-3V4.5 M22 16.5l-3 3-3-3 M11.5 4H16a3 3 0 0 1 3 3v12.5',
  check: 'M9 12.2l2.2 2.2 4-4.4',
  warn: 'M12 4 2.5 20h19z M12 10v4.5M12 17.2v.1',
  hide: 'M3 3l18 18 M10.6 6.1A9.8 9.8 0 0 1 12 6c5 0 8.5 4 9.5 6a14 14 0 0 1-2.7 3.5 M6.6 7.6A14.5 14.5 0 0 0 2.5 12c1 2 4.5 6 9.5 6a9.6 9.6 0 0 0 4.3-1 M9.9 9.9a3 3 0 0 0 4.2 4.2',
  block: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z M5.7 5.7l12.6 12.6',
  restore: 'M4 5v5h5 M4.6 10A8 8 0 1 1 4 13.5',
  user: 'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0z M4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1z',
  lock: 'M5 11h14v10H5z M8 11V7a4 4 0 0 1 8 0v4',
  device: 'M3 4h18v12H3z M8 21h8M12 16v5',
  bell: 'M5 17V11a7 7 0 0 1 14 0v6l2 2H3z M10 22h4',
  logout: 'M10 3H4v18h6 M9 12h12m-5-5 5 5-5 5',
  leave: 'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0z M3 21v-1a6 6 0 0 1 6-6h4 M16 16l5 5M21 16l-5 5',
  bellOff: 'M9 4.7A7 7 0 0 1 19 11v5 M5.6 8.5A7 7 0 0 0 5 11v6l-2 2h14 M10 22h4 M3 3l18 18',
  chevron: 'M6 9l6 6 6-6',
  flag: 'M5 21V4h13l-3 4.5 3 4.5H5',
}
// 아이콘 안쪽 무늬. 선택돼 몸통이 검게 채워지면 흰색으로 바꿔 모양이 남게 한다.
const marks = { create: 'M12 8v8M8 12h8', safety: 'M9 12l2 2 4-4', info: 'M12 11v6M12 7v.4' }
</script>
<template>
  <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true">
    <path :d="paths[name]" />
    <path v-if="marks[name]" class="mark" :d="marks[name]" />
  </svg>
</template>

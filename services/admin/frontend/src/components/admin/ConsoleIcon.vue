<script setup>
// 관제 화면의 아이콘은 모두 24칸 안에 선 굵기 1.8로 그린다.
const icons = {
  first: 'M18 6l-6 6 6 6M11 6l-6 6 6 6',
  previous: 'M15 6l-6 6 6 6',
  next: 'M9 6l6 6-6 6',
  last: 'M6 6l6 6-6 6M13 6l6 6-6 6',
  refresh: 'M20 5v5h-5M4 19v-5h5M19 10a7.5 7.5 0 0 0-13-3M5 14a7.5 7.5 0 0 0 13 3',
  download: 'M12 4v11M7 11l5 5 5-5M5 20h14',
  close: 'M6 6l12 12M18 6L6 18',
  search: 'M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0ZM15.5 15.5 20 20',
  bell: 'M5 10a7 7 0 0 1 14 0v3l2 4H3l2-4ZM10 20q2 3 4 0',
  check: 'M5 12.5l4.5 4.5L19 7.5',
}
defineProps({ name: String, path: String, size: { type: Number, default: 18 } })
</script>
<template>
  <svg class="icon" :width="size" :height="size" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="path || icons[name]" /></svg>
</template>

<script setup>
import { computed } from 'vue'
import { pageCount, pageWindow } from '../../views/admin/numbers'
import ConsoleIcon from './ConsoleIcon.vue'

const props = defineProps({ total: { type: Number, required: true }, size: { type: Number, required: true }, disabled: Boolean })
const page = defineModel({ type: Number, required: true })
const pages = computed(() => pageCount(props.total, props.size))
const text = value => value.toLocaleString('ko-KR')
</script>
<template>
  <!-- 전역의 왼쪽 메뉴 스타일이 nav 태그에 걸려 있어 역할로 표시한다. -->
  <div class="pager" role="navigation" aria-label="페이지 이동">
    <div class="moves">
      <button type="button" aria-label="맨 앞 페이지" title="맨 앞" :disabled="disabled || page <= 1" @click="page = 1"><ConsoleIcon name="first" /></button>
      <button type="button" aria-label="이전 페이지" title="이전" :disabled="disabled || page <= 1" @click="page--"><ConsoleIcon name="previous" /></button>
      <button v-for="n in pageWindow(page, pages)" :key="n" type="button" class="page-number" :aria-label="n + '페이지'"
        :aria-current="n === page ? 'page' : undefined" :disabled="disabled && n !== page" @click="page = n">{{ n }}</button>
      <button type="button" aria-label="다음 페이지" title="다음" :disabled="disabled || page >= pages" @click="page++"><ConsoleIcon name="next" /></button>
      <button type="button" aria-label="맨 뒤 페이지" title="맨 뒤" :disabled="disabled || page >= pages" @click="page = pages"><ConsoleIcon name="last" /></button>
    </div>
    <small role="status">{{ pages > 1 ? `총 ${text(pages)}페이지 중 ${text(page)}페이지, ` : '' }}전체 {{ text(total) }}건</small>
  </div>
</template>
<style scoped>
.pager {display:grid;justify-items:center;gap:8px}
.moves {display:flex;align-items:center;gap:4px}
.moves button {display:grid;place-items:center;min-width:36px;height:36px;padding:0 6px;border-color:transparent}
.moves button:hover:not(:disabled) {background:#edf3ff}
.moves button:disabled {opacity:.35}
.moves .page-number[aria-current] {background:var(--accent);color:white;font-weight:700}
.moves .page-number[aria-current]:hover {background:var(--accent)}
</style>

<script setup>
import { computed, ref } from 'vue'
import { useResource } from '../../api/admin/resource'
import { periodKey, refreshVersion, searchQuery } from '../../api/admin/filters'
import { when } from '../../views/admin/format'

const props = defineProps({ initial: { type: String, default: 'search' } })
const source = ref(props.initial)
const sort = ref('volume')
const selected = ref('')
const states = { final:'확정', provisional:'잠정', partial:'일부 미집계', error:'조회 실패', missing:'미집계' }
const status = { rising:'급상승', steady:'일반', insufficient:'비교 자료 부족', new:'신규' }
const { data, error, busy, reload } = useResource(() => searchQuery.value
  ? 'admin/trends/keywords?' + searchQuery.value + '&source=' + source.value + '&sort=' + sort.value + '&limit=10' : '', refreshVersion, undefined, () => source.value + sort.value + periodKey())
const info = computed(() => data.value?.freshness)
const slots = computed(() => [...(data.value?.series || [])].reverse())
const terms = computed(() => [...new Set(slots.value.flatMap(s => s.items.map(i => i.term)))])
const term = computed(() => terms.value.includes(selected.value) ? selected.value : terms.value[0])
const rows = computed(() => slots.value.map(slot => ({ ...slot, item:slot.items.find(i => i.term === term.value) })))
const peak = computed(() => Math.max(1,...rows.value.map(r => r.item?.doc_count || 0)))
</script>
<template>
  <section class="panel stack keyword-trends" aria-label="키워드 추이">
    <div class="line">
      <h2>키워드 추이</h2>
      <div class="tools">
        <label>출처 <select v-model="source"><option value="search">검색어</option><option value="content">콘텐츠 태그</option></select></label>
        <label>상위 10개 기준 <select v-model="sort"><option value="volume">건수</option><option value="growth">증가율</option><option value="tfidf">TF-IDF</option></select></label>
      </div>
    </div>
    <p v-if="error || info?.state==='error'" role="alert">집계 자료를 확인하지 못했습니다. <button @click="reload">다시 시도</button></p>
    <small v-if="busy">구간별 집계를 읽고 있습니다.</small>
    <template v-else-if="info && info.state!=='error'">
      <small>{{ data.granularity==='day' ? '완료된 한국 날짜' : '완료된 한 시간' }} · {{ states[info.state] }} · 마지막 계산 {{ when(info.computed_at) }} · 기준 {{ when(info.as_of) }}
        <b v-if="info.lag_seconds"> · {{ Math.ceil(info.lag_seconds / 60) }}분 지연</b>
      </small>
      <p v-if="!slots.length">조회 기간에 완료된 구간이 없습니다.</p>
      <template v-else>
        <label v-if="terms.length">키워드
          <select :value="term" @change="selected=$event.target.value"><option v-for="word in terms" :key="word">{{ word }}</option></select>
        </label>
        <div class="history">
          <div v-for="row in rows" :key="row.bucket_start" class="slot">
            <time>{{ when(row.bucket_start) }}</time>
            <span>{{ states[row.state] }}</span>
            <template v-if="row.item">
              <progress :value="row.item.doc_count" :max="peak" :aria-label="term"></progress>
              <b>{{ row.item.doc_count }}건 · {{ row.item.unique_authors }}명</b>
              <span>{{ status[row.item.status] }} {{ row.item.growth_rate==null ? '' : (100*row.item.growth_rate).toFixed(1)+'%' }} · TF-IDF {{ row.item.tfidf_score.toFixed(2) }}</span>
            </template>
            <span v-else class="empty-slot">{{ row.visible_terms==null ? '자료 없음' : row.visible_terms===0 ? '공개 키워드 0개' : '상위 10개에 없음' }}</span>
          </div>
        </div>
      </template>
    </template>
    <small>구간마다 고유 {{ source==='search' ? '검색자' : '작성자' }} 5명 이상인 승인 항목만 표시합니다. 증가율은 직전 구간과 비교합니다.</small>
  </section>
</template>
<style scoped>
.keyword-trends {margin-block:16px; min-width:0}
.history {max-height:320px;overflow:auto}
.slot {display:grid;grid-template-columns:125px 64px minmax(50px,1fr) auto auto;align-items:center;gap:10px;padding:8px 0;font-size:13px}
.empty-slot {grid-column:3/-1}
progress {width:100%;accent-color:var(--accent)}
select {max-width:100%}
@media (max-width:900px) {
  .slot {grid-template-columns:minmax(0,1fr) auto}
  .slot span:last-child {grid-column:1/-1}
}
</style>

<script setup>
import { useResource } from '../../api/admin/resource'
import { periodKey, refreshVersion, searchQuery } from '../../api/admin/filters'
import { when } from '../../views/admin/format'

const { data, error, busy, reload } = useResource(
  () => searchQuery.value ? 'admin/freshness/search?' + searchQuery.value : '', refreshVersion, undefined, periodKey,
)
const labels = { volume: '검색량', quality: '검색 품질', trend: '검색 트렌드' }
const states = { partial: '일부 집계', final: '확정', provisional: '잠정', missing: '미집계 또는 작업 정보 없음',
  delayed: '지연', error: '조회 실패', demo: '시연 자료' }
</script>
<template>
  <section class="panel stack" aria-label="검색 집계 상태">
    <div class="line">
      <h2>검색 집계 상태</h2>
      <small>한국 시간 · 기준은 마지막 집계 구간의 종료 시각</small>
    </div>
    <p v-if="error" role="alert">집계 상태 조회 실패 · 비교 보류 <button @click="reload">다시 시도</button></p>
    <small v-else-if="busy">집계와 비교 구간 확인 중</small>
    <template v-else-if="data?.jobs">
      <div class="sources">
        <div v-for="(item,key) in data.jobs" :key="key">
          <b>{{ labels[key] }}</b>
          <span class="tag" :class="item.state==='final'?'ok':'warn'">{{ states[item.state] }}</span>
          <small>기준 {{ when(item.as_of) }} · 계산 {{ when(item.computed_at) }}</small>
          <small>지연 {{ item.lag_seconds == null ? '—' : item.lag_seconds.toLocaleString()+'초' }}
            · {{ item.comparable ? '비교 가능' : '확정 비교 보류' }}</small>
          <small v-if="item.previous_state && item.previous_state !== 'final'">
            비교 구간 · {{ states[item.previous_state] }}
          </small>
          <small v-if="key === 'volume' && item.state === 'delayed'">
            1분 갱신과 날짜별 마감(다음 날 06시 10분) 중 더 긴 지연을 표시합니다.
          </small>
        </div>
      </div>
      <p v-if="!data.jobs.volume?.comparable" class="muted">
        검색량 비교 구간 {{ when(data.previous_start) }} ~ {{ when(data.previous_end) }} ·
        양쪽 기간이 모두 확정되기 전까지 증가율·급상승·신규는 참고용입니다.
      </p>
    </template>
  </section>
</template>
<style scoped>
.sources {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr));gap:12px}
.sources small {display:block;color:var(--muted);margin-top:5px}
.tag {margin-left:6px}
</style>

<script setup>
import { ref } from 'vue'
import { periodKey, refreshVersion, searchQuery } from '../../api/admin/filters'
import { useResource } from '../../api/admin/resource'
import { when } from '../../views/admin/format'
import { display } from '../../views/admin/numbers'

const scope = ref('all')
const { data, busy, error, reload } = useResource(
  () => searchQuery.value ? 'admin/keywords/conversion?' + searchQuery.value + '&scope=' + scope.value : '',
  refreshVersion, undefined, () => scope.value + periodKey(),
)
const labels = { searches: '정상 검색', results: '결과 있음', posts: '게시글 클릭', views: '상세 열람', reactions: '좋아요·댓글' }
const states = { missing: '미집계', protected: '소수 보호', partial: '일부 집계', final: '확정', provisional: '관찰 중' }
const delays = { ms_under_100:'100ms 미만', ms_100_299:'100~299ms', ms_300_499:'300~499ms', ms_500_plus:'500ms 이상', ms_unknown:'미측정' }
const count = value => value == null ? '미측정' : display(value) + '건'
const rate = (value, pending) => pending ? '관찰 중' : value == null ? '분모 없음' : display(value) + '%'
</script>
<template>
  <section class="panel stack conversion" aria-label="검색에서 게시글 반응까지">
    <div class="line">
      <h2>검색에서 게시글 반응까지</h2>
      <label>처음 검색한 탭
        <select v-model="scope">
          <option value="all">통합</option><option value="posts">게시글</option>
          <option value="users">회원</option><option value="tags">태그</option>
        </select>
      </label>
    </div>
    <p v-if="error" role="alert">검색 전환을 불러오지 못했습니다. <button @click="reload">다시 시도</button></p>
    <p v-else-if="busy" role="status">검색 단계를 읽고 있습니다.</p>
    <div v-else-if="data?.current" class="periods">
      <section v-for="(row, name) in {현재:data.current, 비교:data.previous}" :key="name" class="stack">
        <strong>{{ name }} · {{ states[row.state] }} · {{ row.hours }}/{{ data.hours }}시간</strong>
        <small>{{ when(row.start) }} ~ {{ when(row.end) }}</small>
        <p v-if="row.state==='protected'">검색한 회원이 5명 미만인 시간이 포함되어 이 기간의 수치는 표시하지 않습니다.</p>
        <p v-else-if="!row.stages">집계가 완료된 시간이 없습니다.</p>
        <template v-else>
          <p v-if="row.state==='partial'">모든 지표가 집계된 시간만 표시합니다.</p>
          <p>회원·태그 포함 클릭률 <b>{{ rate(row.click_rate, row.pending) }}</b> · {{ count(row.clicked) }}</p>
          <div v-for="step in row.stages" :key="step.stage" class="step">
            <span>{{ labels[step.stage] }}</span>
            <progress v-if="step.count!=null" :aria-label="name+' '+labels[step.stage]" :max="row.stages[0].count || 1" :value="step.count" /><span v-else />
            <strong>{{ count(step.count) }}</strong>
            <small v-if="step.stage!=='searches'">
              {{ step.count==null || (step.stage==='views' && row.unmeasured) ? '전환 미측정' : '전환 '+rate(step.rate, row.pending) }}
              <template v-if="step.lost!=null"> · 이탈 {{ count(step.lost) }}</template>
            </small>
          </div>
          <small v-if="row.unmeasured">열람 연결 미측정 {{ count(row.unmeasured) }} · 이탈로 세지 않습니다.</small>
          <strong>응답 시간 분포</strong>
          <div v-for="(title,key) in delays" :key="key" class="step">
            <span>{{ title }}</span>
            <progress :aria-label="name+' '+title" :value="row.latency[key]" :max="row.stages[0].count || 1" />
            <span>{{ count(row.latency[key]) }}</span>
          </div>
        </template>
      </section>
    </div>
    <small>탭별 검색 전체를 집계합니다. 클릭률은 결과가 있는 검색 중 10분 안에 결과를 한 번 이상 누른 비율입니다.
      게시글 전환율은 직전 단계 대비 비율입니다. 클릭 후 30분 안에 같은 글을 열고 좋아요나 댓글을 남긴 경우만 마지막 단계에 포함합니다.</small>
  </section>
</template>
<style scoped>
.conversion {min-width:0;margin-block:16px}
.periods {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:24px;align-items:start}
.step {display:grid;grid-template-columns:auto minmax(28px,1fr) auto;gap:4px 10px;align-items:center;font-size:14px}
.step small {grid-column:1/-1;text-align:right}
progress {width:100%;accent-color:var(--accent)}
</style>

<script setup>
import ConsoleIcon from '../../../components/admin/ConsoleIcon.vue'
import SearchWarning from "../../../components/admin/SearchWarning.vue"
defineOptions({name:"ConsoleKeywords"})
import RequestStatus from "../../../components/admin/RequestStatus.vue"
import {useReport} from "../../../api/admin/reports"
import MetricCards from "../../../components/admin/MetricCards.vue"
import {display} from "../numbers"
import {computed,ref} from 'vue'
const {data,busy,error,reload}=useReport("keywords")
import {searchQuery} from "../../../api/admin/filters"
import {searchExport} from "../../../api/admin/searchExport"
import SearchInterest from "../../../components/admin/SearchInterest.vue"
const compared=ref([])
const tab=ref('인기')
const chosen=ref('')
const items=computed(()=>{
  const rows=data.value?.items||[]
  if(tab.value==='급상승')return rows.filter(x=>x.rising).sort((a,b)=>b.volume/b.before-a.volume/a.before)
  return tab.value==='신규'?rows.filter(x=>x.before===0):rows
})
const selected=computed(()=>items.value.find(x=>x.word===chosen.value)||items.value[0])
const states = { partial:'일부 집계', final:'확정', provisional:'잠정', missing:'미집계', error:'조회 오류' }
const hasQuality = row => ['final','partial','provisional'].includes(row.quality_state)
const rate = value => value==null ? '분모 없음' : display(value)+'%'
// 구버전 응답의 clicks는 집계 전에도 0이므로 품질 상태를 먼저 확인한다.
const comparisons={protected:'소수 보호',insufficient:'기준 부족',missing:'비교 불가',new:'신규'}
const columns = [
  ['검색 수 (비교 → 현재)', row => display(row.before)+' → '+display(row.volume)],
  ['증가율', row => comparisons[row.comparison_state] || (row.before===0 ? '신규' : row.growth==null ? '—' : rate(row.growth))],
  ['무결과율', row => row.empty==null ? '—' : rate(row.zero_rate)],
  ['클릭 횟수', row => hasQuality(row) ? display(row.clicks) : '—'],
  ['클릭률', row => hasQuality(row) ? rate(row.click_rate) : '—'],
  ['검색 후 반응률', row => hasQuality(row) ? rate(row.reaction_rate) : '—'],
]
const detail = computed(() => {
  const row = selected.value
  const quality = hasQuality(row)
  const total = quality ? row.quality_searches : row.keyword_id ? row.raw_volume : row.volume
  const empty = quality ? row.quality_zero_results : row.empty
  const counts = total==null ? [] : [['검색',total],['결과 있음',total-empty],['무결과',empty]]
  if (quality) counts.push(['클릭한 검색',row.clicked_searches],['반응한 검색',row.reacted_searches])
  return { total, counts, differs: total!==row.volume || empty!==row.empty }
})
import KeywordTrends from "../../../components/admin/KeywordTrends.vue"
import SearchConversion from "../../../components/admin/SearchConversion.vue"
</script>
<template>
  <RequestStatus :busy="busy" :error="error" @retry="reload" />
  <section v-if="data" class="stack">
    <SearchWarning :report="data" />
    <MetricCards :items="[{name:'공개 검색어',value:data.available?data.items.length:null,hint:'상위 100개 이내'},
      {name:'급상승',value:data.available?data.items.filter(x=>x.rising).length:null},
      {name:'신규',value:data.available?data.items.filter(x=>x.before===0).length:null},
      {name:'무결과 50% 이상',value:data.available?data.items.filter(x=>x.zero_rate>=50).length:null}]" />
    <article class="panel stack">
      <div class="line"><h2>검색어 순위</h2><div class="segment" role="group" aria-label="순위 기준">
        <button v-for="t in ['인기','급상승','신규']" :key="t" :aria-pressed="tab===t"
          @click="tab=t">{{ t }}</button></div>
        <div v-if="searchQuery" class="tools">
          <span class="muted">{{ tab }} · 검색어 제외</span>
          <a v-for="format in ['csv','xlsx']" :key="format" download class="with-icon"
            :href="searchExport(searchQuery,tab,format)"><ConsoleIcon name="download" />{{ format==='csv' ? '품질 CSV' : 'Excel' }}</a>
        </div>
      </div>
      <small v-if="data.ranking_state==='legacy'">분 단위 집계가 연결되지 않아 기존 검색량을 표시합니다. 관심도는 제공하지 않습니다.</small>
      <small v-else-if="data.ranking_state==='uninitialized'">분 단위 순위 집계 가동 전입니다. 기존 검색량을 표시하며 관심도 비교는 첫 집계 후 제공됩니다.</small>
      <template v-else-if="data.ranking_state">
        <small>현재 구간 {{ states[data.ranking_state] }} · 비교 구간 {{ states[data.comparison_period_state] }}
          · 회원의 전체·게시글·태그 검색에서 같은 단어는 분당 1건만 순위에 반영합니다.</small>
        <small>한 시간에 고유 검색자가 5명 이상인 승인 검색어를 표시합니다. 급상승은 비교 구간 10건 이상, 순증 5건 이상입니다. 비교 구간 0건은 신규, 1~9건은 기준 부족입니다.
          한 시간이라도 자료가 누락된 구간은 비교하지 않습니다.</small>
      </template>
      <p v-if="!items.length" class="muted">{{ data.available?'표시 조건을 충족한 키워드가 없습니다.':'아직 집계된 공개 검색어가 없습니다.' }}</p>
      <div v-else class="scroll"><table>
        <thead><tr><th>검색어</th><th v-for="[title] in columns" :key="title" class="number">{{ title }}</th><th>품질 집계</th></tr></thead>
        <tbody><tr v-for="row in items" :key="row.word">
          <td><button :class="{primary:selected.word===row.word}" :aria-pressed="selected.word===row.word" @click="chosen=row.word">{{ row.word }}</button></td>
          <td v-for="[title,value] in columns" :key="title" class="number" :data-title="title">{{ value(row) }}</td>
          <td><span class="tag" :class="{ok:row.quality_state==='final',warn:['error','partial'].includes(row.quality_state)}">{{ states[row.quality_state] || '미집계' }}</span></td>
        </tr></tbody>
      </table></div>
      <small v-if="selected?.keyword_id">고유 검색자는 {{ selected.word }} 기준 시간당 최대 {{ display(selected.hourly_peak) }}명입니다.
        품질은 최초 검색에서 재전송만 제외하며, 미집계 시 무결과율은 기존 검색량 기준입니다.</small>
      <small v-else>승인된 검색어 중 한 시간에 고유 검색자가 5명 이상인 항목만 표시합니다.
        품질 미집계·조회 오류 시 무결과율은 순위 집계 기준입니다.</small>
    </article>
    <SearchInterest v-if="data.items[0]?.keyword_id" v-model="compared" :items="data.items" />
    <article v-if="selected" class="panel stack">
      <div class="line"><h2>검색 품질 · {{ selected.word }}</h2>
        <strong v-if="hasQuality(selected)">클릭 {{ display(selected.clicks) }}회 · {{ states[selected.quality_state] }}</strong>
      </div>
      <p v-if="selected.quality_state==='error'" role="alert">품질 통계를 불러오지 못했습니다. <button @click="reload">다시 시도</button></p>
      <p v-if="selected.keyword_id" class="muted">
        {{ hasQuality(selected) ? '품질 건수는 분당 반복 검색을 포함합니다.' :
          detail.total==null ? '검색 품질 자료가 없습니다.' : '클릭과 반응은 미집계 상태이며 아래는 기존 검색량입니다.' }}
      </p>
      <p v-else-if="!hasQuality(selected)" class="muted">클릭과 반응은 확인할 수 없습니다. 아래 건수는 순위 집계 기준입니다.</p>
      <p v-else-if="detail.differs" class="muted">순위 집계는 검색 {{ display(selected.volume) }}건, 무결과 {{ display(selected.empty) }}건입니다. 아래는 품질 집계 기준입니다.</p>
      <div v-for="[name,n] in detail.counts" :key="name" class="bar">
        <span>{{ name }}</span><progress :value="n" :max="detail.total || 1" :aria-label="name"></progress><b>{{ display(n) }}건</b>
      </div>
      <small v-if="hasQuality(selected)">클릭률은 결과가 있는 검색 중 10분 안에 한 번 이상 클릭한 검색의 비율입니다.
        검색 후 반응률은 클릭한 검색 중 클릭 후 30분 안에 같은 글에 반응한 검색의 비율입니다.</small>
    </article>
  </section>
  <SearchConversion />
  <KeywordTrends />
</template>
<style scoped>
.bar {display:grid;grid-template-columns:80px minmax(0,1fr) 90px;align-items:center;gap:12px}
.bar b {text-align:right}
progress {width:100%;accent-color:var(--accent)}
h2,td button {white-space:normal;overflow-wrap:anywhere}
.scroll {max-height:28rem;container-type:inline-size}
th {position:sticky;top:0}
@container(max-width:760px){
  thead {position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
  table,tbody {display:block}
  tr {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;padding:12px 0}
  tr + tr {border-top:1px solid var(--line)}
  .ops td,.ops td.number {height:auto;padding:0;border:0;text-align:left;white-space:normal;overflow-wrap:anywhere}
  td.number::before {content:attr(data-title);display:block;font-size:12px;color:var(--muted)}
  td:last-child {grid-column:2;grid-row:1;align-self:center}
}
</style>

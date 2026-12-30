<script setup>
import SearchFreshness from "./SearchFreshness.vue"
import {computed,onUnmounted} from 'vue'
import {filters as f,query as defaultQuery,searchQuery,refresh,selectPeriod} from '../../api/admin/filters'
import {useResource} from '../../api/admin/resource'
import {when} from '../../views/admin/format'
const props = defineProps({title:String,stats:Boolean,page:String})
const query = computed(() => props.page === 'search' ? searchQuery.value : defaultQuery.value)
const searchPeriod = computed(() => {
  if (props.page !== 'search' || !query.value) return ''
  const params = new URLSearchParams(query.value)
  return when(params.get('from')) + ' ~ ' + when(params.get('to'))
})
const downloads = {statistics:[['joins','가입']],traffic:[['traffic','활동']],content:[['posts','게시글'],['comments','댓글']],
  retention:[['retention','재방문']],search:[['search','검색 순위']]}
const periods = [[1,'1시간'],[24,'24시간'],[168,'7일'],[720,'30일'],[0,'직접 지정']]
const {data,error} = useResource(()=>'admin/freshness?t='+f.now)
const timer = setInterval(()=>{if(f.auto && !document.hidden) refresh()},60000)
onUnmounted(()=>clearInterval(timer))
</script>
<template>
  <header>
    <h1>{{ title }}</h1>
    <div class="tools">
      <span v-if="error" class="tag warn">집계 상태 확인 실패</span>
      <span v-else-if="data" class="tag" :class="data.state==='ready'?'ok':'warn'">
        {{ data.state==='demo'?'로컬 시연 자료 · '+when(data.computed_at):data.state==='missing'?'미집계':(data.state==='delayed'?'집계 지연 ':'집계 완료 ')+when(data.computed_at)+' · '+data.lag_seconds+'초' }}
      </span>
      <slot name="alerts" />
      <label><input v-model="f.auto" type="checkbox"> 자동 갱신 1분</label>
      <button v-if="stats" @click="refresh">새로고침</button>
    </div>
    <div v-if="stats" class="tools filters">
      <div class="period"><button v-for="[n,label] in periods" :key="n" :aria-pressed="f.hours===n"
        @click="selectPeriod(n)">{{ page==='search' && n===1 ? '직전 완료 1시간' : label }}</button></div>
      <template v-if="!f.hours">
        <input v-model="f.start" type="date" aria-label="시작일">
        <input v-model="f.end" type="date" aria-label="종료일">
      </template>
      <label>비교 <select v-model="f.compare"><option value="previous">직전 같은 길이</option>
        <option value="day_ago">전일</option><option value="week_ago">전주</option></select></label>
      <label>단위 <select v-model="f.unit"><option value="hour">시간별</option><option value="day">일별</option></select></label>
      <small v-if="searchPeriod">조회 {{ searchPeriod }} KST (종료 시각 미포함)</small>
      <small v-else>기준 {{ when(f.now) }} KST</small>
      <template v-if="query"><a v-for="[metric,label] in downloads[page]" :key="metric" download
        :href="'/api/admin/stats/'+metric+'/export?'+query">{{ label }} CSV ↓</a></template>
      <slot />
      <p v-if="!query" role="alert">시작일과 종료일을 31일 이내로 선택하세요.</p>
    </div>
  </header>
  <SearchFreshness v-if="page==='search' && query" />
</template>
<style scoped>
.filters {width:100%;color:#606674;font-size:13px}
.period {display:flex;flex-wrap:wrap;padding:3px;border-radius:9px;background:#f0f2f5}
.period button {border:0;background:transparent;font-size:13px;padding:6px 10px}
.period [aria-pressed=true] {background:white;color:#171a22;box-shadow:0 1px 3px #13224120}
input {accent-color:var(--accent)}
.tools label {white-space:nowrap}
</style>

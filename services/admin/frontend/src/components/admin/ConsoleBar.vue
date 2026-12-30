<script setup>
import LiveBadge from './LiveBadge.vue'
import ConsoleIcon from './ConsoleIcon.vue'
import SearchFreshness from "./SearchFreshness.vue"
import {computed,onMounted,onUnmounted} from 'vue'
import {filters as f,query as defaultQuery,searchQuery,refresh,selectPeriod} from '../../api/admin/filters'
import {useResource} from '../../api/admin/resource'
import {when} from '../../views/admin/format'
import {ago} from '../../views/admin/numbers'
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
const {data,error} = useResource(()=>'admin/freshness?t='+f.now,undefined,undefined,()=>'freshness')
// 글·댓글·가입 수는 원본을 바로 세므로 집계 작업과 상관없이 늘 최신이다.
const direct = computed(()=>['overview','statistics','content'].includes(props.page))
// 화면의 값이 집계된 시각. 집계 작업의 결과는 서버가 알려 준 지난 시간에서 거꾸로 계산해 내 컴퓨터 시계가 달라도 맞는다.
const since = computed(()=>!data.value ? 0 : Date.now()-(direct.value ? 0 : (data.value.lag_seconds??0)*1000))
const batch = computed(()=>{
  const {state,lag_seconds} = data.value ?? {}
  if(state==='delayed') return '집계 지연 · '+ago(lag_seconds)+'에 멈춤'
  if(direct.value) return ''
  return {demo:'로컬 시연 자료',missing:'집계 기록 없음'}[state] ?? ''
})
const done = computed(()=>data.value && (direct.value || data.value.state==='ready'))
const timer = setInterval(()=>{if(!document.hidden) refresh()},60000)
// 다른 탭에 다녀오면 다음 1분을 기다리지 않고 바로 맞춘다.
const back = () => {if(!document.hidden && Date.now()-f.now>=60000) refresh()}
onMounted(()=>document.addEventListener('visibilitychange',back))
onUnmounted(()=>{clearInterval(timer); document.removeEventListener('visibilitychange',back)})
</script>
<template>
  <header>
    <h1>{{ title }}</h1>
    <div class="tools">
      <template v-if="stats">
        <span v-if="batch" class="tag state" :class="data.state==='delayed'?'warn':'idle'" :title="'마지막 집계 '+when(data.computed_at)">{{ batch }}</span>
        <span v-if="error" class="tag state warn">갱신 실패</span>
        <LiveBadge v-else-if="done" :since="since" title="1분마다 저절로 갱신합니다" />
      </template>
      <slot name="alerts" />
    </div>
    <div v-if="stats" class="tools filters">
      <div class="segment" role="group" aria-label="조회 기간"><button v-for="[n,label] in periods" :key="n" :aria-pressed="f.hours===n"
        @click="selectPeriod(n)">{{ page==='search' && n===1 ? '직전 완료 1시간' : label }}</button></div>
      <template v-if="!f.hours">
        <input v-model="f.start" type="date" aria-label="시작일">
        <input v-model="f.end" type="date" aria-label="종료일">
      </template>
      <small v-if="searchPeriod">조회 {{ searchPeriod }} KST (종료 시각 미포함)</small>
      <template v-if="query"><a v-for="[metric,label] in downloads[page]" :key="metric" download class="with-icon"
        :href="'/api/admin/stats/'+metric+'/export?'+query"><ConsoleIcon name="download" />{{ label }} CSV</a></template>
      <slot />
      <p v-if="!query" role="alert">시작일과 종료일을 31일 이내로 선택하세요.</p>
    </div>
  </header>
  <div v-if="page==='search' && query" class="page status"><SearchFreshness /></div>
</template>
<style scoped>
.state {display:inline-flex;align-items:center;gap:7px;height:36px;padding:0 14px;border-radius:9px;font-size:13px;line-height:1;font-weight:500}
.idle {color:#4d5563;background:#eef1f5}
.state::before {content:'';width:7px;height:7px;border-radius:50%;background:currentColor}
.status {padding-bottom:0}
.filters {width:100%;color:#606674;font-size:13px}
</style>

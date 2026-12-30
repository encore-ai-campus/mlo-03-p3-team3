<script setup>
import ConsoleIcon from '../../../components/admin/ConsoleIcon.vue'
defineOptions({name:"ConsoleDashboard"})
import RequestStatus from "../../../components/admin/RequestStatus.vue"
import {useReport} from "../../../api/admin/reports"
import MetricCards from "../../../components/admin/MetricCards.vue"
import {computed,ref,defineAsyncComponent} from 'vue'
import {label,when} from '../format'
import ActivityChart from '../../../components/admin/ActivityChart.vue'
const ContentGaps = defineAsyncComponent(() => import('../../../components/admin/ContentGaps.vue'))
const showGaps = ref(false)
const {data,busy,error,reload}=useReport("dashboard")
const activities={series:['게시글','건'],responses:['댓글','건'],signups:['가입','명']}
const activity=ref('series')
const severity={critical:'긴급',high:'높음',medium:'검토',low:'참고',unrated:'미분류'}
const cards=computed(()=>{
  const d=data.value
  const items=[]
  if(d.series)items.push({name:'현재 회원',value:d.users,href:'#statistics',hint:'탈퇴 제외'},
    {name:'일간 활동 회원',value:d.dau,href:'#traffic',hint:d.dau!=null?'마지막 집계 구간':'미집계'},
    {name:'신규 가입',...d.joined,href:'#statistics'},{name:'게시글 작성',...d.posts,href:'#content'},
    {name:'댓글 작성',...d.comments,href:'#content'},{name:'유효 검색',value:d.searches,href:'#search'})
  if(d.recent)items.push({name:'활성 사건',value:Object.values(d.severity).reduce((a,b)=>a+b,0),href:'#reports',hint:'미종결'},
    {name:'미처리 신고',value:d.pending,href:'#reports',hint:'검토 중 포함',critical:d.pending>0})
  return items
})
</script>
<template>
  <section class="stack">
    <div class="panel line">
      <div>
        <h2>글이 부족한 주제</h2>
        <p class="muted">검색에 비해 공개 글이 적은 주제를 하루 단위로 확인합니다.</p>
      </div>
      <button :aria-expanded="showGaps" @click="showGaps = !showGaps">
        {{ showGaps ? '목록 닫기' : '글감 목록 보기' }}
      </button>
    </div>
    <ContentGaps v-if="showGaps" />
  </section>
  <RequestStatus :busy="busy" :error="error" @retry="reload" />
  <section v-if="data" class="stack">
    <MetricCards :items="cards" />
    <ActivityChart v-if="data.series" :title="activities[activity][0]" :unit="activities[activity][1]" :rows="data[activity]"
      :empty="'이 기간에 새 '+activities[activity][0]+' 기록이 없습니다'">
      <div class="segment" role="group" aria-label="활동 종류"><button v-for="([name],key) in activities" :key="key" :aria-pressed="activity===key" @click="activity=key">{{ name }}</button></div>
    </ActivityChart>
      <article v-if="data.recent" class="panel stack">
        <h2>안전 현황</h2>
        <div v-if="Object.keys(data.severity).length" class="tools"><span v-for="(n,key) in data.severity" :key="key" class="tag warn">{{ severity[key]||key }} {{ n }}</span></div>
        <p v-else class="muted">열린 사건이 없습니다.</p>
        <div class="line"><strong>최근 신고</strong><a href="#reports" class="with-icon">검토하기<ConsoleIcon name="next" :size="16" /></a></div>
        <div v-for="r in data.recent" :key="r.id" class="line">
          <span>{{ label(r.target_type) }} #{{ r.target_id }} · {{ label(r.reason) }}</span><small>{{ when(r.created_at) }}</small>
        </div>
      </article>
    <p class="muted">현재 회원과 미처리 건수는 실시간 기준입니다. 기간별 작성 건수에는 삭제된 글도 포함됩니다.</p>
  </section>
</template>

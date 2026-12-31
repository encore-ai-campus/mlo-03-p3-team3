<script setup>
import {inject,ref,unref,watch} from 'vue'
import {useResource} from '../../api/admin/resource'
import {label,when} from '../../views/admin/format'
import {pageCount} from '../../views/admin/numbers'
import ConsoleIcon from './ConsoleIcon.vue'
import ListPager from './ListPager.vue'
import ReportDetail from './ReportDetail.vue'
import RequestStatus from './RequestStatus.vue'
const props=defineProps({source:String})
const status=ref(''),severity=ref(''),assignee=ref(''),item=ref(null),page=ref(1),SIZE=10
const notify=inject('notify',()=>{})
const names={N04:' 반복 검색',N09:' 광고 클릭률'}
watch([status,severity,assignee],()=>{page.value=1; item.value=null})
watch(page,()=>{item.value=null})
const {data,error,busy,reload}=useResource(()=>{
  const params=new URLSearchParams({source:props.source,limit:SIZE,page:page.value})
  for(const [key,value] of Object.entries({status,severity,assignee}))if(value.value)params.set(key,value.value)
  return 'admin/incidents?'+params
})
watch(()=>unref(data),value=>{if(value?.total && !value.items.length)page.value=pageCount(value.total,SIZE)})
function changed(message){notify(message);item.value=null;reload()}
</script>
<template>
  <section class="stack">
    <div class="tools">
      <select v-model="status" aria-label="상태"><option value="">상태 전체</option>
        <option v-for="k in ['open','in_review','actioned','dismissed']" :key="k" :value="k">{{ label(k) }}</option>
      </select>
      <select v-model="severity" aria-label="심각도"><option value="">심각도 전체</option>
        <option v-for="k in ['critical','high','medium','low']" :key="k" :value="k">{{ label(k) }}</option>
      </select>
      <select v-model="assignee" aria-label="담당자"><option value="">담당 전체</option>
        <option value="me">내 담당</option><option value="none">미배정</option>
      </select>
      <button class="with-icon" @click="changed('')"><ConsoleIcon name="refresh" />새로고침</button>
    </div>
    <RequestStatus :busy="busy" :error="error" @retry="reload" />
    <div class="split">
      <article v-if="data" class="panel stack">
        <h2>사건 목록</h2>
        <p v-if="!data.items.length" class="muted">조건에 맞는 탐지 사건이 없습니다.</p>
        <button v-for="row in data.items" :key="row.id" class="row" :aria-pressed="item?.id===row.id" @click="item=row">
          <span class="tag warn">{{ label(row.severity) }}</span><b>{{ row.rule }}{{ names[row.rule] }} #{{ row.id }}</b>
          <span>{{ label(row.status) }}</span><small>{{ when(row.created_at) }}</small>
        </button>
        <ListPager v-if="data.total" v-model="page" :total="data.total" :size="SIZE" />
      </article>
      <article class="panel stack">
        <h2>사건 상세</h2>
        <p v-if="!item" class="muted">목록에서 확인할 사건을 선택하세요.</p>
        <template v-else>
        <strong>규칙 {{ item.rule }} v{{ item.version }}</strong>
        <p v-if="item.rule==='N04' && item.window_seconds">
          반복 검색 · {{ item.window_seconds }}초 동안 검색 {{ Number(item.observed) }}회 완료 · 기준 {{ Number(item.threshold) }}회 이상
        </p>
        <p v-else-if="item.ads">
          {{ item.ads.date }} · 본 광고 {{ item.ads.seen }}개 가운데 {{ item.count }}개 클릭({{ Number(item.observed) }}%) · 기준 {{ Number(item.threshold) }}% 이상 · 광고비 {{ item.ads.spend.toLocaleString() }}원.
          잘못된 클릭이면 관리자가 <a href="#adbilling">광고비 화면</a>에서 과금을 취소합니다.
        </p>
        <p v-else>실측 {{ item.observed }} / 기준 {{ item.threshold }} · 적중 {{ item.count }}회</p>
        <ReportDetail :key="item.id" :report="item" @assigned="reload" @changed="changed" @refresh="changed" />
        </template>
      </article>
    </div>
  </section>
</template>
<style scoped>
.row {display:grid;grid-template-columns:52px minmax(0,1fr) 72px 96px;align-items:center;gap:12px;text-align:left}
.row .tag {justify-self:start}
.row b {overflow-wrap:anywhere}
.row small {text-align:right}
@media(max-width:560px){.row{grid-template-columns:52px minmax(0,1fr) auto}.row small{grid-column:2/-1;text-align:left}}
button[aria-pressed=true]{background:#f1f6ff;border-color:var(--accent)}
</style>

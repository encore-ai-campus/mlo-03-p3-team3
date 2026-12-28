<script setup>
import {ref,watch} from 'vue'
import {useResource} from '../../api/admin/resource'
import {label,when} from '../../views/admin/format'
import ReportDetail from './ReportDetail.vue'
import RequestStatus from './RequestStatus.vue'
const props=defineProps({source:String})
const status=ref(''),severity=ref(''),assignee=ref(''),item=ref(null),cursor=ref(''),notice=ref('')
watch([status,severity,assignee],()=>{cursor.value=''; item.value=null})
const {data,error,busy,reload}=useResource(()=>{
  const params=new URLSearchParams({source:props.source})
  for(const [key,value] of Object.entries({status,severity,assignee,cursor}))if(value.value)params.set(key,value.value)
  return 'admin/incidents?'+params
})
function changed(message){notice.value=message;item.value=null;reload()}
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
      <button @click="changed('')">새로고침</button>
    </div>
    <p v-if="notice" role="status">{{ notice }}</p>
    <RequestStatus :busy="busy" :error="error" @retry="reload" />
    <div class="split">
      <article v-if="data" class="panel stack">
        <h2>사건 목록</h2>
        <p v-if="!data.items.length" class="muted">조건에 맞는 탐지 사건이 없습니다.</p>
        <button v-for="row in data.items" :key="row.id" class="row" :aria-pressed="item?.id===row.id" @click="item=row">
          <span class="tag warn">{{ label(row.severity) }}</span><b>{{ row.rule }} #{{ row.id }}</b>
          <span>{{ label(row.status) }}</span><small>{{ when(row.created_at) }}</small>
        </button>
        <div v-if="cursor || data.next_cursor" class="tools"><button v-if="cursor" @click="cursor='';item=null">처음</button>
          <button v-if="data.next_cursor" @click="cursor=data.next_cursor;item=null">다음</button></div>
      </article>
      <article class="panel stack">
        <h2>사건 상세</h2>
        <p v-if="!item" class="muted">목록에서 확인할 사건을 선택하세요.</p>
        <template v-else>
        <strong>규칙 {{ item.rule }} v{{ item.version }}</strong>
        <p>실측 {{ item.observed }} / 기준 {{ item.threshold }} · 적중 {{ item.count }}회</p>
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

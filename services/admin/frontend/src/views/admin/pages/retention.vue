<script setup>
defineOptions({name:"ConsoleRetention"})
import RequestStatus from "../../../components/admin/RequestStatus.vue"
import {useReport} from "../../../api/admin/reports"
import MetricCards from "../../../components/admin/MetricCards.vue"
import {display} from "../numbers"
import {when} from "../format"
const {data,busy,error,reload}=useReport("retention", { refreshOnSameQuery: true })
const days=[1,7,30]
const steps=['가입','첫 열람','첫 팔로우 또는 글','첫 반응']
</script>
<template>
  <RequestStatus :busy="busy" :error="error" @retry="reload" />
  <section v-if="data" class="stack">
    <MetricCards :items="[{name:'기간 내 가입',value:data.signups,unit:'명'},{name:'첫 글 작성자',value:data.authors,unit:'명'},
      {name:'가입 → 첫 글',value:data.rate,unit:'%',hint:'조회 종료 시점까지'},{name:'가입일 코호트',value:data.cohorts.length,unit:'개'}]" />
    <article class="panel stack">
      <h2>가입 이후 단계별 전환</h2>
      <p v-if="!data.snapshot" class="muted">열람·반응 이벤트가 집계되면 단계별 인원과 이탈이 표시됩니다.</p>
      <template v-else>
        <small>{{ when(data.snapshot) }} 기준 · {{ data.provisional?'잠정':'확정' }} · 마지막 집계 구간</small>
        <div v-for="(label,i) in steps" :key="label" class="step">
          <span>{{ label }}</span>
          <progress :value="data.funnel[i]||0" :max="data.funnel[0]||1" :aria-label="label" />
          <b>{{ display(data.funnel[i]) }}</b>
          <small v-if="i && data.funnel[i-1]!=null && data.funnel[i]!=null">이탈 {{ display(data.funnel[i-1]-data.funnel[i]) }}</small>
        </div>
      </template>
    </article>
    <article class="panel stack">
      <h2>가입일별 재방문율</h2>
      <small>선택 기간에 걸친 한국 시간 기준 가입일입니다. 관찰 중인 값은 확정 후 표시됩니다.</small>
      <p v-if="!data.cohorts.length" class="muted">아직 집계된 가입일이 없습니다.</p>
      <div v-else class="scroll"><table>
        <thead><tr><th>가입일</th><th class="number">가입자</th><th v-for="n in days" :key="n" class="number">D{{ n }}</th></tr></thead>
        <tbody><tr v-for="row in data.cohorts" :key="row.date"><td>{{ row.date }}</td><td class="number">{{ display(row.size) }}</td>
          <td v-for="n in days" :key="n" class="number" :style="{backgroundColor:'rgba(44,109,246,'+((row.days[n]?.rate||0)/280)+')'}">
            {{ row.days[n]?.rate!=null ? row.days[n].rate+'%' : row.days[n]?.final===false?'관찰 중':'—' }}
          </td></tr></tbody></table></div>
    </article>
  </section>
</template>
<style scoped>
.step b {text-align:right}
.step {display:grid;grid-template-columns:120px minmax(20px,1fr) 55px 90px;align-items:center;gap:8px}
progress {width:100%;accent-color:var(--accent)}
@media(max-width:560px){.step{grid-template-columns:112px minmax(20px,1fr) 46px}.step small{grid-column:2/4}}
</style>

<script setup>
import ConsoleIcon from '../../../components/admin/ConsoleIcon.vue'
defineOptions({name:"ConsoleMembers"})
import RequestStatus from "../../../components/admin/RequestStatus.vue"
import {useReport} from "../../../api/admin/reports"
import MetricCards from "../../../components/admin/MetricCards.vue"
import ActivityGrid from '../../../components/admin/ActivityGrid.vue'
import ActivityChart from '../../../components/admin/ActivityChart.vue'
import {label} from '../format'
const {data,busy,error,reload}=useReport("members", { refreshOnSameQuery: true })

</script>
<template>
  <RequestStatus :busy="busy" :error="error" @retry="reload" />
  <section v-if="data" class="stack">
    <MetricCards :items="[{name:'누적 가입',value:data.total},{name:'현재 가입 회원',value:data.total-(data.states.withdrawn||0)},
      {name:'기간 내 가입',...data.joined},{name:'회원 순증',value:data.joined.value-data.withdrawn},
      {name:'DAU',value:data.latest.dau},{name:'WAU',value:data.latest.wau},{name:'MAU',value:data.latest.mau},
      {name:'DAU / MAU',value:data.latest.mau && data.latest.dau!=null?Math.round(1000*data.latest.dau/data.latest.mau)/10:null,unit:'%'}]" />
    <div class="split">
      <ActivityChart title="가입 추이" unit="명" :rows="data.series" />
      <section class="panel stack">
        <h2>현재 계정 상태</h2>
        <div v-for="key in ['active','suspended','withdrawn']" :key="key" class="line">
          <span>{{ label(key) }}</span><strong>{{ data.states[key]||0 }}명</strong>
        </div>
        <a href="#traffic" class="with-icon">이용자 트래픽 보기<ConsoleIcon name="next" :size="16" /></a>
      </section>
    </div>
    <ActivityGrid :rows="data.heat" />
  </section>
</template>

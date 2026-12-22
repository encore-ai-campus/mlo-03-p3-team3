<script setup>
defineOptions({name:'ConsoleTraffic'})
import {useReport} from '../../../api/admin/reports'
import MetricCards from '../../../components/admin/MetricCards.vue'
import ActivityGrid from '../../../components/admin/ActivityGrid.vue'
import RequestStatus from '../../../components/admin/RequestStatus.vue'
const {data,error,busy,reload}=useReport('members', { refreshOnSameQuery: true })
</script>
<template>
  <RequestStatus :error="error" :busy="busy" @retry="reload" />
  <section v-if="data" class="stack">
    <MetricCards :items="[{name:'시간별 활동자',value:data.latest.active_users},
      {name:'최근 5분 활동자',value:data.latest.active_5m},
      {name:'분석 세션',value:data.latest.sessions},{name:'피드 조회',value:data.latest.feed_views}]" />
    <p class="muted">선택한 기간의 마지막 활동 집계입니다. 로그인 세션과 구분하며 시스템 요청량은 Grafana에서 확인합니다.</p>
    <ActivityGrid :rows="data.heat" />
  </section>
</template>

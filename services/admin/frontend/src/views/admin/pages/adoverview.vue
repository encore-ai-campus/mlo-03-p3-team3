<script setup>
import ConsoleIcon from '../../../components/admin/ConsoleIcon.vue'
import { computed, ref } from 'vue'
import { useResource } from '../../../api/admin/resource'
import MetricCards from '../../../components/admin/MetricCards.vue'
import ActivityChart from '../../../components/admin/ActivityChart.vue'
import RequestStatus from '../../../components/admin/RequestStatus.vue'
import { CAMPAIGN } from '../ads'
defineOptions({ name: 'ConsoleAdOverview' })
const days = ref(7)
const now = useResource(() => 'admin/ads/dashboard?days=' + days.value)
const cards = computed(() => {
  const data = now.data.value
  return [
    { name: '진행 중인 캠페인', value: data.campaigns.ACTIVE ?? 0, unit: '개', hint: '지금 나가고 있는 광고' },
    // 캠페인 심사는 광고 처리에서 소재까지 함께 한다. 소재만 남았으면 소재 심사로 보낸다.
    { name: '심사 대기', value: data.waiting.campaigns + data.waiting.creatives, unit: '건', hint: `캠페인 ${data.waiting.campaigns}, 소재 ${data.waiting.creatives} · 심사하러 가기`,
      href: !data.waiting.campaigns && data.waiting.creatives ? '#ads' : '#adflow' },
    { name: '내보낸 횟수', value: data.served, unit: '회', hint: `최근 ${data.days}일` },
    { name: '사용한 광고비', value: data.spend, unit: '원', hint: `최근 ${data.days}일 · 가상 잔액 ${data.balance.toLocaleString('ko-KR')}원` },
  ]
})
const rows = computed(() => now.data.value.daily.map(day => ({ label: day.date, value: day.served })))
const others = computed(() => Object.entries(now.data.value.campaigns).filter(([key]) => key !== 'ACTIVE'))
</script>
<template>
  <section class="stack">
    <div class="tools">
      <div class="segment" role="group" aria-label="조회 기간"><button v-for="n in [7, 30]" :key="n" :aria-pressed="days === n" @click="days = n">최근 {{ n }}일</button></div>
      <button class="with-icon" @click="now.reload"><ConsoleIcon name="refresh" />새로고침</button>
    </div>
    <RequestStatus :busy="now.busy.value" :error="now.error.value" @retry="now.reload" />
    <template v-if="now.data.value">
      <MetricCards :items="cards" />
      <ActivityChart title="날짜별 내보낸 횟수" unit="회" :rows="rows"><small>오늘 포함, 한국 시간</small></ActivityChart>
      <p v-if="others.length" class="tools"><small v-for="[key, n] in others" :key="key">{{ CAMPAIGN[key] }} {{ n }}개</small></p>
    </template>
  </section>
</template>

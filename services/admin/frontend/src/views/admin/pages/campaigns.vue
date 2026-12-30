<script setup>
import CampaignPanel from '../../../components/admin/CampaignPanel.vue'
import DirectoryView from '../../../components/admin/DirectoryView.vue'
import MetricCards from '../../../components/admin/MetricCards.vue'
import { CAMPAIGN, won } from '../ads'
import { display, percent } from '../numbers'
defineOptions({ name: 'ConsoleCampaigns' })
const columns = { name: '캠페인', review_status: '심사', delivery_status: '송출', served: '내보낸 횟수', clicks: '클릭', click_rate: '클릭률', spend: '쓴 광고비', used: '예산 사용률' }
const rate = (part, whole) => part == null || !whole ? '—' : percent(part, whole).toLocaleString('ko-KR') + '%'
const cards = sum => [
  { name: '캠페인', value: sum.campaigns, unit: '개', hint: '지금 고른 조건' },
  { name: '내보낸 횟수', value: sum.served, unit: '회', hint: '시작부터 지금까지' },
  { name: '클릭', value: sum.clicks, unit: '회', hint: '클릭률 ' + rate(sum.clicks, sum.served) },
  { name: '쓴 광고비', value: sum.spend, unit: '원', hint: '전체 예산 ' + won(sum.total_budget) + '의 ' + rate(sum.spend, sum.total_budget) },
]
</script>
<template>
  <DirectoryView title="캠페인" path="ad-campaigns" :columns="columns" :labels="CAMPAIGN" :extras="['clicks', 'click_rate', 'used']"
    filter="review_status" :statuses="['pending', 'approved', 'rejected', 'draft']">
    <template #summary="{ data }"><MetricCards v-if="data?.summary" :items="cards(data.summary)" /></template>
    <template #cell-name="{ row }"><b class="name" :title="row.name">{{ row.name }}</b><small>{{ row.advertiser_name }}</small></template>
    <template #cell-clicks="{ row }">{{ display(row.clicks) }}</template>
    <template #cell-click_rate="{ row }">{{ rate(row.clicks, row.served) }}</template>
    <template #cell-spend="{ row }">{{ won(row.spend) }}<small>예산 {{ won(row.total_budget) }}</small></template>
    <template #cell-used="{ row }">{{ rate(row.spend, row.total_budget) }}
      <span class="meter" aria-hidden="true"><i v-if="row.spend" :style="{ width: Math.min(100, percent(row.spend, row.total_budget) ?? 0) + '%' }"></i></span></template>
    <template #default="{ item, changed }"><CampaignPanel :key="item.id" :item="item" @done="changed" /></template>
  </DirectoryView>
</template>
<style scoped>
.name { display: block; overflow: hidden; text-overflow: ellipsis; }
.meter { display: block; width: 72px; height: 4px; margin: 7px 0 0 auto; border-radius: 2px; background: #e6eaf0; overflow: hidden; }
.meter i { display: block; min-width: 4px; height: 100%; border-radius: 2px; background: var(--accent); }
</style>

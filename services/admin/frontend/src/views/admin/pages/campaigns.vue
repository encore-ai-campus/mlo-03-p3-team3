<script setup>
import { api } from '../../../api/admin/session'
import AdReview from '../../../components/admin/AdReview.vue'
import DirectoryView from '../../../components/admin/DirectoryView.vue'
import ReasonForm from '../../../components/admin/ReasonForm.vue'
import { CAMPAIGN, campaignSteps } from '../ads'
import { tone, when } from '../format'
defineOptions({ name: 'ConsoleCampaigns' })
const columns = { name: '캠페인', advertiser_name: '광고주', status: '상태', served: '내보낸 횟수', ends_at: '종료' }
const change = id => (step, reason) =>
  api(`admin/ad-campaigns/${id}/${step}`, { method: 'POST', body: { reason } })
</script>
<template>
  <DirectoryView v-slot="{ item, changed }" title="캠페인" path="ad-campaigns" :columns="columns" :labels="CAMPAIGN"
    :statuses="['draft', 'active', 'paused', 'ended']">
    <div class="line"><h3>{{ item.name }}</h3><span class="tag" :class="tone(item.status)">{{ CAMPAIGN[item.status] }}</span></div>
    <p>{{ item.advertiser_name }} · @{{ item.advertiser_handle }}</p>
    <p>{{ when(item.starts_at) }} ~ {{ when(item.ends_at) }}</p>
    <p>내보낸 횟수 {{ item.served.toLocaleString('ko-KR') }}회</p>
    <template v-if="campaignSteps(item.status).length">
      <ReasonForm :key="item.id" :steps="campaignSteps(item.status)" :danger="['end']" :run="change(item.id)" @done="changed" />
      <p class="muted">잠시 멈춘 캠페인은 광고주가 다시 켤 수 있습니다. 정책 위반이면 아래 소재를 노출 중단하세요.</p>
    </template>
    <template v-for="group in item.groups" :key="group.id">
      <template v-for="creative in group.creatives" :key="creative.id">
        <h3>소재 #{{ creative.id }}</h3>
        <AdReview :item="creative" @done="changed" />
      </template>
    </template>
  </DirectoryView>
</template>

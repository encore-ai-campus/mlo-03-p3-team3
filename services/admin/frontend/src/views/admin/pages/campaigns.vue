<script setup>
import CampaignPanel from '../../../components/admin/CampaignPanel.vue'
import DirectoryView from '../../../components/admin/DirectoryView.vue'
import { CAMPAIGN } from '../ads'
defineOptions({ name: 'ConsoleCampaigns' })
const columns = { name: '캠페인', advertiser_name: '광고주', review_status: '심사', delivery_status: '송출', served: '내보낸 횟수' }
</script>
<template>
  <DirectoryView v-slot="{ item, changed }" title="캠페인" path="ad-campaigns" :columns="columns" :labels="CAMPAIGN"
    filter="review_status" :statuses="['pending', 'approved', 'rejected', 'draft']">
    <CampaignPanel :key="item.id" :item="item" @done="changed" />
  </DirectoryView>
</template>

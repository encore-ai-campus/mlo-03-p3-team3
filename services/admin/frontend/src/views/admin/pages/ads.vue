<script setup>
import AdReview from '../../../components/admin/AdReview.vue'
import DirectoryView from '../../../components/admin/DirectoryView.vue'
import { REVIEW } from '../ads'
defineOptions({ name: 'ConsoleAds' })
const columns = { headline: '제목', advertiser_name: '광고주', review_status: '상태', created_at: '신청일' }
</script>
<template>
  <DirectoryView v-slot="{ item, changed }" title="광고" path="ad-creatives" :columns="columns" inline :labels="REVIEW"
    filter="review_status" :statuses="['pending', 'approved', 'rejected', 'suspended']">
    <AdReview :key="item.id" :item="item" @done="changed" />
  </DirectoryView>
</template>

<script setup>
import { inject } from 'vue'
import AdReview from '../../../components/admin/AdReview.vue'
import AdvertiserPanel from '../../../components/admin/AdvertiserPanel.vue'
import DirectoryView from '../../../components/admin/DirectoryView.vue'
defineOptions({ name: 'ConsoleAds' })
// 광고주 등록 API는 관리자만 쓸 수 있다. 운영자는 심사만 한다.
const role = inject('consoleRole', null)
const columns = { headline: '제목', advertiser_name: '광고주', review_status: '상태', created_at: '신청일' }
</script>
<template>
  <section class="stack">
    <DirectoryView v-slot="{ item, changed }" title="광고" path="ad-creatives" :columns="columns" inline
      filter="review_status" :statuses="['pending', 'approved', 'rejected', 'suspended']">
      <AdReview :key="item.id" :item="item" @done="changed" />
    </DirectoryView>
    <AdvertiserPanel v-if="role === 'admin'" />
  </section>
</template>

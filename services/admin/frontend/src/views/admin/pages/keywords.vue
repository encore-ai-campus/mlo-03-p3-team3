<script setup>
import DirectoryView from '../../../components/admin/DirectoryView.vue'
import KeywordReview from '../../../components/admin/KeywordReview.vue'
import { keywordStatuses } from '../../../api/admin/keywords'

defineOptions({ name: 'AdminKeywords' })
const columns = { id: '번호', word: '검색어', review_status: '상태', first_seen_at: '등록 시각' }
</script>
<template>
  <section class="stack">
    <div class="line">
      <p class="muted">승인된 검색어 중 공개 기준을 충족한 항목만 순위에 표시됩니다. 개인정보는 입력하지 마세요.</p>
      <a href="#audit">감사 기록에서 검색어 심사 이력 확인</a>
    </div>
    <DirectoryView v-slot="{ item, changed, reload }" path="search-keywords" title="검색어"
      :columns="columns" placeholder="검색어 찾기" :statuses="keywordStatuses" inline>
      <KeywordReview :key="item.id + ':' + item.reviewed_at" :item="item" @done="changed" @reload="reload" />
    </DirectoryView>
  </section>
</template>

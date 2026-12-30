<script setup>
import { computed, ref } from 'vue'
import { keywordStatuses, reviewKeyword } from '../../api/admin/keywords'
import { label, tone, when } from '../../views/admin/format'
import ReasonForm from './ReasonForm.vue'

const props = defineProps({ item: { type: Object, required: true } })
const emit = defineEmits(['done', 'reload'])
const stale = ref(false)
const steps = computed(() => stale.value ? [] : keywordStatuses
  .filter(status => status !== props.item.review_status && !(props.item.masked && status === 'approved'))
  .map(status => [status, label(status)]))

async function save(status, reason) {
  try {
    await reviewKeyword(props.item, status, reason)
  } catch (error) {
    if (error.status !== 409) throw error
    stale.value = true
    emit('reload')
    throw new Error('이미 변경된 검색어입니다. 갱신된 목록에서 다시 선택해 주세요.', { cause: error })
  }
}
</script>
<template>
  <div class="line">
    <h3>#{{ item.id }} · {{ item.masked ? '개인정보 의심 · 가림' : item.word }}</h3>
    <span class="tag" :class="tone(item.review_status)">{{ label(item.review_status) }}</span>
  </div>
  <small>등록 {{ when(item.first_seen_at) }} · 최근 심사 {{ when(item.reviewed_at) }}</small>
  <p v-if="item.masked" class="muted">개인정보가 의심되는 검색어는 승인할 수 없습니다.</p>
  <small>심사 사유는 감사 기록에 남습니다. 검색어 원문이나 연락처, 이메일, 웹 주소는 적지 마세요.</small>
  <ReasonForm :steps="steps" :run="save" :danger="['excluded']" @done="message => emit('done', message)" />
</template>

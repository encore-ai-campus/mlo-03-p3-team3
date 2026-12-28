<script setup>
import { ref } from 'vue'
import { api } from '../../../api/admin/session'
import AdvertiserForm from '../../../components/admin/AdvertiserForm.vue'
import CreditForm from '../../../components/admin/CreditForm.vue'
import DirectoryView from '../../../components/admin/DirectoryView.vue'
import ReasonForm from '../../../components/admin/ReasonForm.vue'
import { won } from '../ads'
import { label, tone, when } from '../format'
defineOptions({ name: 'ConsoleAdvertisers' })
const columns = { name: '이름', handle: '아이디', status: '상태', created_at: '등록일' }
const added = ref(0)
const notice = ref('')
const change = id => (step, reason) =>
  api(`admin/advertisers/${id}/${step}`, { method: 'POST', body: { reason } })
function registered(message) {
  notice.value = message
  added.value++
}
</script>
<template>
  <section class="stack">
    <AdvertiserForm @done="registered" />
    <p v-if="notice" class="panel" role="status">{{ notice }}</p>
    <DirectoryView v-slot="{ item, changed }" :key="added" title="광고주" path="advertisers" :columns="columns"
      :statuses="['active', 'suspended']" placeholder="이름 또는 아이디">
      <h3>{{ item.name }} · @{{ item.handle }}</h3>
      <p><span class="tag" :class="tone(item.status)">{{ label(item.status) }}</span></p>
      <p>남은 잔액 <b>{{ won(item.balance) }}</b> (가상 금액)</p>
      <p v-if="item.contact_name || item.contact_phone">담당자 {{ item.contact_name }} {{ item.contact_phone }}</p>
      <p v-if="item.suspend_reason">정지 사유: {{ item.suspend_reason }}</p>
      <p>등록 {{ when(item.created_at) }} / 마지막 변경 {{ when(item.updated_at) }}</p>
      <CreditForm :key="'credit' + item.id" :advertiser-id="item.id" @done="changed" />
      <h3>계정 상태</h3>
      <p class="muted">{{ item.status === 'active'
        ? '정지하면 이 광고주의 모든 광고가 멈추고, 광고주 사이트도 쓸 수 없습니다.'
        : '정지를 풀면 진행 중이던 광고가 다시 나갑니다.' }}</p>
      <ReasonForm :key="item.id" :steps="item.status === 'active' ? [['suspend', '계정 정지']] : [['restore', '정지 해제']]"
        :danger="['suspend']" :run="change(item.id)" @done="changed" />
    </DirectoryView>
  </section>
</template>

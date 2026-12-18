<script setup>
defineOptions({name:'AdminAudit'})
import DirectoryView from '../../../components/admin/DirectoryView.vue'
import { label, when } from '../format'

const columns = {created_at:'처리 시각',actor:'담당자',action:'조치',target_type:'대상',target_id:'번호'}
const actions = ['review','reveal','hide','restore','dismiss','suspend','unsuspend']
</script>

<template>
  <DirectoryView v-slot="{item}" path="audit" title="운영 기록" :columns="columns" filter="action"
    :statuses="actions" placeholder="담당자 아이디 검색" query-field="actor" inline>
    <h3>{{ label(item.action) }} · {{ label(item.target_type) }} #{{ item.target_id }}</h3>
    <p class="muted">@{{ item.actor }} · {{ when(item.created_at) }}</p>
    <p>{{ label(item.before_state) }} → {{ label(item.after_state) }}</p>
    <p>{{ item.reason }}</p>
    <small class="muted">요청 ID {{ item.request_id }}</small>
  </DirectoryView>
</template>

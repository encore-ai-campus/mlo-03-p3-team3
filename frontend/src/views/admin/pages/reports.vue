<script setup>
defineOptions({name:'AdminReports'})
import DirectoryView from '../../../components/admin/DirectoryView.vue'
import ReportDetail from '../../../components/admin/ReportDetail.vue'

const columns = {id:'신고 번호', target_id:'게시글 번호', reason_code:'유형', status:'상태', created_at:'접수일'}
</script>

<template>
  <DirectoryView v-slot="{item,changed,reload}" path="reports" title="게시글 신고" :columns="columns"
    :statuses="['received','pending','in_review','actioned','dismissed']" inline>
    <ReportDetail :key="item.id" :report="item" @assigned="reload" @changed="changed" @refresh="changed" />
  </DirectoryView>
</template>

<script setup>
defineOptions({name:'AdminPosts'})
import DirectoryView from '../../../components/admin/DirectoryView.vue'
import ActionForm from '../../../components/admin/ActionForm.vue'
import { label, when } from '../format'
const columns = { id:'번호',title:'제목',author:'작성자',status:'상태',created_at:'작성일' }
</script>
<template>
  <DirectoryView v-slot="{item,changed}" path="posts" title="게시글" :columns="columns"
    placeholder="제목 또는 작성자 검색" :statuses="['active','hidden','deleted']">
    <h3>{{ item.title }}</h3>
    <p class="muted">{{ item.author || '작성자 없음' }} · {{ when(item.created_at) }} · {{ label(item.status) }}</p>
    <p class="content">{{ item.content || '삭제된 게시글입니다.' }}</p>
    <ActionForm v-if="item.status !== 'deleted'" target="post" :id="item.id"
      :action="item.status === 'hidden' ? 'restore' : 'hide'" @changed="changed" />
  </DirectoryView>
</template>
<style scoped>
.content {white-space:pre-wrap;overflow-wrap:anywhere;max-height:32vh;overflow:auto}
</style>

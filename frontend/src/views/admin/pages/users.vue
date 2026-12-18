<script setup>
defineOptions({name:'AdminUsers'})
import {inject} from 'vue'
import RoleForm from '../../../components/admin/RoleForm.vue'
import DirectoryView from '../../../components/admin/DirectoryView.vue'
import ActionForm from '../../../components/admin/ActionForm.vue'
import { label, when } from '../format'
const role=inject('consoleRole',null)
const columns = {handle:'아이디',nickname:'이름',role:'역할',status:'상태',created_at:'가입일'}
</script>
<template>
  <DirectoryView v-slot="{item,changed}" path="users" key-field="handle" title="회원" :columns="columns"
    placeholder="아이디 또는 이름 검색" :statuses="['active','suspended','withdrawn']">
    <h3>{{ item.nickname }} · @{{ item.handle }}</h3>
    <p>{{ label(item.role) }} · {{ label(item.status) }}</p>
    <p>가입 {{ when(item.created_at) }} / 최근 활동 {{ when(item.last_active_at) }}</p>
    <p v-if="item.suspended_until">정지 만료 {{ when(item.suspended_until) }}</p>
    <p>작성 {{ item.post_count }}건 · 계정 신고 {{ item.report_count }}건</p>
    <ActionForm v-if="item.role === 'member' && item.status !== 'withdrawn'" target="user" :id="item.id"
      :action="item.status === 'suspended' ? 'unsuspend' : 'suspend'" @changed="changed" />
    <RoleForm v-if="role==='admin' && item.status==='active' && ['member','operator','analyst'].includes(item.role)"
      :key="item.id" :item="item" @changed="changed" />
    <h3>최근 조치 이력</h3>
    <small v-if="!item.history.length">계정 조치가 없습니다.</small>
    <div v-for="row in item.history" :key="row.id" class="line">
      <span>{{ label(row.action) }}</span><small>{{ when(row.created_at) }}</small>
    </div>
  </DirectoryView>
</template>

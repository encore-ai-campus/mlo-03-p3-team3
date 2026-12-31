<script setup>
defineOptions({name:'AdminPosts'})
import { ref } from 'vue'
import IncidentQueue from '../../../components/admin/IncidentQueue.vue'
const list=ref(false)
import DirectoryView from '../../../components/admin/DirectoryView.vue'
import ActionForm from '../../../components/admin/ActionForm.vue'
import { useResource } from '../../../api/admin/resource'
import { label, when } from '../format'
const quality=useResource(()=>'admin/quality')
const columns = { id:'번호',title:'제목',author:'작성자',status:'상태',created_at:'작성일' }
</script>
<template>
  <div class="stack">
  <article class="panel stack" aria-labelledby="content-quality-title">
    <div class="line">
      <h2 id="content-quality-title">콘텐츠 안전 관제 · 최근 7일</h2>
      <button :disabled="quality.busy.value" @click="quality.reload">새로고침</button>
    </div>
    <p v-if="quality.busy.value" class="muted" role="status">배치 집계를 불러오는 중입니다.</p>
    <p v-else-if="quality.error.value" role="alert">
      배치 집계를 불러오지 못했습니다. {{ quality.error.value }}
      <button @click="quality.reload">다시 시도</button>
    </p>
    <template v-else-if="quality.data.value">
      <small v-if="quality.data.value.through">탐지일 {{ quality.data.value.through }}까지 · 이의제기 판정 반영</small>
      <small v-else>전일 배치 전 · 최근 처리 결과</small>
      <p v-if="!Object.keys(quality.data.value.policies || {}).length" class="muted">
        {{ quality.data.value.through ? '집계 기간에 정책 기반 사건이 없습니다.' : '완료된 배치 집계가 없습니다.' }}
      </p>
      <div v-else class="scroll">
        <table>
          <thead><tr><th>탐지 규칙</th><th class="number">적중</th><th class="number">사건</th><th class="number">확정</th><th class="number">오탐</th></tr></thead>
          <tbody><tr v-for="(row,rule) in quality.data.value.policies" :key="rule">
            <td>{{ rule }}</td>
            <td class="number">{{ row.hits ?? '—' }}</td>
            <td class="number">{{ row.incidents ?? '—' }}</td>
            <td class="number">{{ row.actioned }}</td>
            <td class="number">{{ row.dismissed }}</td>
          </tr></tbody>
        </table>
      </div>
    </template>
  </article>
  <div class="tools"><button :class="{primary:!list}" @click="list=false">탐지 사건</button>
    <button :class="{primary:list}" @click="list=true">게시글 관리</button></div>
  <IncidentQueue v-if="!list" source="content_rule" />
  <DirectoryView v-else v-slot="{item,changed}" path="posts" title="게시글" :columns="columns"
    placeholder="제목 또는 작성자 검색" :statuses="['active','hidden','deleted']">
    <h3>{{ item.title }}</h3>
    <p class="muted">{{ item.author || '작성자 없음' }} · {{ when(item.created_at) }} · {{ label(item.status) }}</p>
    <p class="content">{{ item.content || '삭제된 게시글입니다.' }}</p>
    <ActionForm v-if="item.status !== 'deleted'" target="post" :id="item.id"
      :action="item.status === 'hidden' ? 'restore' : 'hide'" @changed="changed" />
  </DirectoryView>
  </div>
</template>
<style scoped>
.content {white-space:pre-wrap;overflow-wrap:anywhere;max-height:32vh;overflow:auto}
</style>

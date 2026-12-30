<script setup>
import {refreshVersion} from '../../api/admin/filters'
import {useResource} from '../../api/admin/resource'
import {when} from '../../views/admin/format'
import {display} from '../../views/admin/numbers'
import RequestStatus from './RequestStatus.vue'
const {data,busy,error,reload}=useResource(()=>'admin/content/surge',refreshVersion,undefined,()=>'surge')
const times=row=>(row.interested/row.usual).toFixed(1)+'배'
</script>
<template>
  <RequestStatus :busy="busy" :error="error" @retry="reload" />
  <article v-if="data" class="panel stack">
    <h2>지금 급증한 게시글</h2>
    <p v-if="data.state==='missing'" class="muted">급증 집계가 아직 시작되지 않았습니다.</p>
    <template v-else>
      <p v-if="data.state==='quiet'" class="muted">최근 30분 동안 새 집계가 없습니다. 이용이 적거나 집계가 멈춘 상태입니다.</p>
      <p v-if="!data.posts.length" class="muted">최근 1시간 동안 급증한 게시글이 없습니다.</p>
      <div v-else class="scroll"><table>
        <thead><tr><th>게시글</th><th>급증 시각</th><th class="number">관심 회원</th><th class="number">평소</th><th class="number">증가</th><th class="number">본 회원</th></tr></thead>
        <tbody><tr v-for="row in data.posts" :key="row.id">
          <td class="title" :title="row.title">{{ row.title }}</td><td>{{ when(row.window_end) }}</td>
          <td class="number">{{ display(row.interested) }}명</td><td class="number">{{ row.usual.toFixed(1) }}명</td>
          <td class="number">{{ times(row) }}</td><td class="number">{{ display(row.viewers) }}명</td>
        </tr></tbody>
      </table></div>
      <small>마지막 집계 {{ when(data.latest) }} · 관심 회원은 5분 동안 5초 이상 본 회원 수, 평소는 직전 1시간의 5분 평균입니다. 조회 기간과 관계없이 최근 1시간을 표시합니다.</small>
    </template>
  </article>
</template>
<style scoped>.title{max-width:280px;overflow:hidden;text-overflow:ellipsis}</style>

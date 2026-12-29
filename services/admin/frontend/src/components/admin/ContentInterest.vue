<script setup>
import {computed} from 'vue'
import {useReport} from '../../api/admin/reports'
import {display} from '../../views/admin/numbers'
import RequestStatus from './RequestStatus.vue'
const {data,busy,error,reload}=useReport('content/interest')
const types={text:'텍스트',image:'이미지',video:'영상'}
const tabs={high:'관심 높음',quiet:'조용한 관심',skipped:'건너뜀 많음'}
const hints={high:'5초 이상 본 비율이 높은 순서입니다.',
  quiet:'관심 비율은 중간보다 높지만 노출당 좋아요는 중간 이하인 글입니다.',
  skipped:'0.5초 안에 지나친 비율이 높은 순서입니다.'}
const tab=defineModel({default:'high'})
const items=computed(()=>data.value?.posts[tab.value]||[])
const seconds=ms=>ms==null?'데이터 부족':(ms/1000).toFixed(1)+'초'
const rate=value=>value==null?'데이터 부족':value+'%'
</script>
<template>
  <RequestStatus :busy="busy" :error="error" @retry="reload" />
  <template v-if="data">
    <article class="panel stack">
      <h2>유형별 관심도</h2>
      <p v-if="!data.types.length" class="muted">체류 시간이 아직 집계되지 않았습니다.</p>
      <div v-else class="scroll"><table>
        <thead><tr><th>유형</th><th class="number">노출</th><th class="number">체류 시간</th><th class="number">관심</th><th class="number">건너뜀</th><th class="number">영상 완주</th></tr></thead>
        <tbody><tr v-for="row in data.types" :key="row.content_type">
          <td>{{ types[row.content_type]||row.content_type }}</td><td class="number">{{ display(row.exposures) }}</td>
          <td class="number">{{ seconds(row.dwell_ms) }}</td><td class="number">{{ rate(row.interest_rate) }}</td><td class="number">{{ rate(row.skip_rate) }}</td>
          <td class="number">{{ row.content_type==='video'?rate(row.completion_rate):'—' }}</td>
        </tr></tbody>
      </table></div>
      <small>{{ data.from }} ~ {{ data.to }} 하루 단위 집계 · 관심은 5초 이상, 건너뜀은 0.5초 미만으로 본 노출의 비율입니다.</small>
    </article>
    <article v-if="data.types.length" class="panel stack">
      <div class="line"><h2>게시글별 관심도</h2><div class="tools">
        <button v-for="(name,key) in tabs" :key="key" :aria-pressed="tab===key"
          :class="{primary:tab===key}" @click="tab=key">{{ name }}</button></div></div>
      <p v-if="!items.length" class="muted">표시 조건을 충족한 게시글이 없습니다.</p>
      <div v-else class="scroll"><table>
        <thead><tr><th>게시글</th><th>유형</th><th class="number">노출</th><th class="number">체류 시간</th><th class="number">관심</th><th class="number">건너뜀</th><th class="number">좋아요</th></tr></thead>
        <tbody><tr v-for="row in items" :key="row.id">
          <td class="title" :title="row.title">{{ row.title }}</td><td>{{ types[row.content_type]||row.content_type }}</td>
          <td class="number">{{ display(row.exposures) }}</td><td class="number">{{ seconds(row.dwell_ms) }}</td>
          <td class="number">{{ rate(row.interest_rate) }}</td><td class="number">{{ rate(row.skip_rate) }}</td><td class="number">{{ display(row.likes) }}</td>
        </tr></tbody>
      </table></div>
      <small>{{ hints[tab] }} 노출이 50번 이상인 게시글을 10개까지 표시합니다.</small>
    </article>
  </template>
</template>
<style scoped>.title{max-width:280px;overflow:hidden;text-overflow:ellipsis}</style>

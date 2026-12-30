<script setup>
defineOptions({name:"ConsoleContent"})
import RequestStatus from "../../../components/admin/RequestStatus.vue"
import {useReport} from "../../../api/admin/reports"
import MetricCards from "../../../components/admin/MetricCards.vue"
import {display} from "../numbers"
import {ref} from 'vue'
import ActivityChart from '../../../components/admin/ActivityChart.vue'
import ContentInterest from '../../../components/admin/ContentInterest.vue'
import ContentSurge from '../../../components/admin/ContentSurge.vue'
const {data,busy,error,reload}=useReport("content", { refreshOnSameQuery: true })
const comments=ref(true)
const interest=ref('high')
const types={text:'텍스트',image:'이미지',video:'영상'}
import KeywordTrends from "../../../components/admin/KeywordTrends.vue"
</script>
<template>
  <RequestStatus :busy="busy" :error="error" @retry="reload" />
  <section v-if="data" class="stack">
    <MetricCards :items="[{name:'새 게시글',...data.posts},{name:'댓글 작성',...data.comments},
      {name:'유지된 좋아요',...data.likes},{name:'유지된 팔로우',...data.follows}]" />
    <ActivityChart :title="comments?'댓글 작성 추이':'게시글 작성 추이'" :rows="comments?data.responses:data.series">
      <div class="segment" role="group" aria-label="작성 종류"><button :aria-pressed="!comments" @click="comments=false">게시글</button>
        <button :aria-pressed="comments" @click="comments=true">댓글</button></div>
    </ActivityChart>
    <article class="panel stack">
      <h2>유형별 게시글과 반응</h2>
      <p v-if="!data.types.length" class="muted">유형별 분석이 아직 집계되지 않았습니다.</p>
      <div v-else class="scroll"><table>
        <thead><tr><th>유형</th><th class="number">작성</th><th class="number">삭제</th><th class="number">댓글</th><th class="number">좋아요</th><th class="number">열람</th></tr></thead>
        <tbody><tr v-for="row in data.types" :key="row.content_type">
          <td>{{ types[row.content_type]||row.content_type }}</td>
          <td v-for="key in ['posts','deleted','comments','likes','views']" :key="key" class="number">{{ display(row[key]) }}</td>
        </tr></tbody>
      </table></div>
      <small>상단의 좋아요와 팔로우는 기간에 생성되어 현재 남아 있는 수입니다. 유형별 표에는 분석 이벤트의 발생 수를 표시합니다.</small>
    </article>
    <ContentSurge />
    <ContentInterest v-model="interest" />
  </section>
  <KeywordTrends initial="content" />
</template>

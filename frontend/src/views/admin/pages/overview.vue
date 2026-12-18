<script setup>
defineOptions({ name: 'AdminOverview' })
import { useResource } from '../../../api/admin/resource'
import RequestStatus from '../../../components/admin/RequestStatus.vue'
import { cards, when, label, tone } from '../format'
import { sections } from '../sections'
import TrendChart from '../../../components/admin/TrendChart.vue'

const { data, busy, error, reload } = useResource(() => 'admin/overview')
</script>
<template>
  <RequestStatus :busy="busy" :error="error" @retry="reload" />
  <section v-if="data" class="stack">
    <div class="line">
      <span class="muted">{{ when(data.computed_at) }} 기준 · 한국 시간</span>
      <button @click="reload">↻ 새로고침</button>
    </div>
    <div class="metrics">
      <article v-for="item in cards(data.metrics)" :key="item.key" class="panel" :class="item.key">
        <div class="line"><b>{{ item.name }}</b>
          <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path :d="sections[item.icon][1]"/></svg>
        </div>
        <strong>{{ item.value }}</strong> {{ item.unit }}
        <p class="muted">{{ item.caption }}</p>
      </article>
    </div>
    <div v-if="'users' in data.metrics" class="charts">
      <TrendChart metric="joins" title="신규 가입 추이" />
      <TrendChart metric="posts" title="게시글 작성 추이" />
    </div>
    <section v-if="data.recent" class="panel stack">
      <div class="line"><h2>최근 신고</h2><a href="#reports">게시글 신고 보기 →</a></div>
      <p v-if="!data.recent.length" class="muted">접수된 신고가 없습니다.</p>
      <div v-else class="scroll"><table>
        <thead><tr><th>번호</th><th>신고 대상</th><th>사유</th><th>접수 일시</th><th>상태</th></tr></thead>
        <tbody><tr v-for="row in data.recent" :key="row.id">
          <td class="muted">#{{ row.id }}</td><td>{{ label(row.target_type) }} #{{ row.target_id }}</td>
          <td>{{ label(row.reason) }}</td><td>{{ when(row.created_at) }}</td>
          <td><span class="tag" :class="tone(row.status)">{{ label(row.status) }}</span></td>
        </tr></tbody>
      </table></div>
    </section>
  </section>
</template>

<style scoped>
.charts {display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(min(340px,100%),1fr))}
.metrics {display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(min(195px,100%),1fr))}
strong {display:inline-block;font-size:32px;letter-spacing:-1px;margin:8px 0 4px}
svg {padding:7px;color:#275cd7;background:#eef3ff;border-radius:10px}
.pending svg {background:#fff1e5;color:#ce6308}
.posts svg {background:#e0f7f3;color:#158576}
.joined svg {background:#f0edff;color:#7352d4}
</style>

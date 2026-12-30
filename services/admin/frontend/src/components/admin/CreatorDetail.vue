<script setup>
import { computed, inject, nextTick, onMounted, ref, watch } from 'vue'
import { detailPath, reviewsPath, useCreator, useCreatorReviews } from '../../api/admin/creators'
import { display } from '../../views/admin/numbers'
import { when } from '../../views/admin/format'
import { authorName, canReview, change, checkLabel, decisions, percent, reviewLabels, series, signed, trend, weekRange } from '../../views/admin/creators'
import RequestStatus from './RequestStatus.vue'
import SeriesPanel from './SeriesPanel.vue'
import CreatorReview from './CreatorReview.vue'

const props = defineProps({
  authorId: { type: String, required: true }, week: { type: String, required: true },
})
const title = ref(null)
onMounted(() => nextTick(() => title.value?.focus()))

const role = inject('consoleRole', null)
const notify = inject('notify', () => {})
const { data, busy, error, reload } = useCreator(() => detailPath(props.authorId, { until: props.week }))
const rows = computed(() => data.value ? trend(data.value.weeks, data.value.publications) : [])
const current = computed(() => rows.value.find(row => row.week_start === props.week))
const warnings = computed(() => current.value?.quality_warning?.checks ?? [])
const name = computed(() => authorName(data.value ?? { author_id: props.authorId }))

const allWeeks = ref(false)
const cursor = ref(null)
const history = ref([])
const historyNotice = ref('')
const historyWeek = computed(() => allWeeks.value ? null : props.week)
watch(historyWeek, () => {
  cursor.value = null
  history.value = []
  historyNotice.value = ''
}, { flush: 'sync' })
const reviews = useCreatorReviews(() => reviewsPath({
  week: historyWeek.value, authorId: props.authorId, cursor: cursor.value,
}), () => {
  cursor.value = null
  history.value = []
  historyNotice.value = '목록이 갱신되어 처음부터 다시 표시합니다.'
})
watch(reviews.data, page => {
  if (page) history.value = cursor.value ? history.value.concat(page.items) : page.items
})
function refreshHistory() {
  history.value = []
  if (cursor.value) cursor.value = null
  else reviews.reload()
}
function refresh() {
  reload()
  refreshHistory()
}
function done(message) {
  notify(message)
  refresh()
}
const charts = computed(() => [
  ['쓴 글', '건', series(rows.value, row => row.post_count)],
  ['받은 노출', '회', series(rows.value, row => row.received_exposure_count)],
  ['반응률', '%', series(rows.value, row => percent(row.engagement_rate, 2))],
  ['팔로워 수', '명', series(rows.value, row => row.follower_count)],
])
const statusName = row => ({ unpublished: '미게시', provisional: '잠정', final: '확정' })[row.publication_state]
</script>

<template>
  <section class="stack" aria-labelledby="creator-title">
    <div class="line">
      <div>
        <a :href="'#creators?week='+week">← 계정 목록</a>
        <h2 id="creator-title" ref="title" tabindex="-1">{{ name }}</h2>
      </div>
      <div class="tools">
        <span v-if="current?.is_virtual" class="tag">가상 회원</span>
        <span v-if="current?.is_suspended" class="tag warn">정지</span>
        <span v-else-if="current?.is_suspended === null" class="tag">정지 미상</span>
        <button type="button" @click="refresh">새로고침</button>
      </div>
    </div>
    <RequestStatus :busy="busy" :error="error" @retry="reload" />
    <div v-if="warnings.length" class="panel stack" role="alert">
      <strong>데이터 품질 경고</strong>
      <span v-for="item in warnings" :key="item.check_id">
        {{ item.check_id }} · {{ checkLabel(item.check_id) }}{{ item.status === 'error' ? ' (확인 실패)' : '' }}
      </span>
    </div>
    <template v-if="data">
      <div v-if="data.weeks.length" class="grid">
        <SeriesPanel v-for="[title, unit, points] in charts" :key="title" :title="title + ' 추이'" :unit="unit" :rows="points" :compare="false" />
      </div>
      <article class="panel stack">
        <div class="line"><h2>주별 수치</h2><small>KST 월요일 기준</small></div>
        <div class="scroll" tabindex="0" role="region" aria-label="계정 주별 수치 표"><table>
          <thead><tr><th>주</th><th>게시 상태</th><th class="number">글</th><th class="number">노출</th><th class="number">열람</th><th class="number">본 회원</th>
            <th class="number">좋아요</th><th class="number">북마크</th><th class="number">댓글</th><th class="number">반응률</th><th class="number">4주 대비</th>
            <th class="number">팔로워 +</th><th class="number">팔로워 −</th><th class="number">팔로워 수</th><th class="number">숨긴 글</th><th class="number">제재</th></tr></thead>
          <tbody><tr v-for="row in rows.toReversed()" :key="row.week_start">
            <td>{{ weekRange(row.week_start) }}</td>
            <td><span class="tag" :class="row.is_final?'ok':'warn'">{{ statusName(row) }}</span>
              <small v-if="row.metric_version"> · {{ row.metric_version }}</small></td>
            <template v-if="row.missing"><td colspan="14" class="muted">{{ row.publication_state === 'unpublished' ? '게시 대기' : '계정 활동 행 없음' }}</td></template>
            <template v-else>
              <td class="number">{{ display(row.post_count) }}</td><td class="number">{{ display(row.received_exposure_count) }}</td>
              <td class="number">{{ display(row.received_view_count) }}</td><td class="number">{{ display(row.viewer_count) }}</td>
              <td class="number">{{ display(row.received_like_count) }}</td><td class="number">{{ display(row.received_bookmark_count) }}</td>
              <td class="number">{{ display(row.received_comment_count) }}</td>
              <td class="number">{{ row.engagement_rate==null?'노출 부족':percent(row.engagement_rate,2)+'%' }}</td>
              <td class="number">{{ change(row.engagement_change_ratio) }}</td>
              <td class="number">{{ signed(row.received_follow_count) }}</td>
              <td class="number">{{ row.lost_follower_count==null?'미상':row.lost_follower_count ? '−'+display(row.lost_follower_count) : '0' }}</td>
              <td class="number">{{ row.follower_count==null?'미상':display(row.follower_count) }}</td>
              <td class="number" :class="{alert:row.hidden_post_count}">{{ display(row.hidden_post_count) }}</td>
              <td class="number" :class="{alert:row.sanction_count}">{{ row.sanction_count==null?'미상':display(row.sanction_count) }}</td>
            </template>
          </tr></tbody>
        </table></div>
      </article>
    </template>
    <div class="split">
      <article class="panel stack">
        <div class="line"><h2>{{ weekRange(week) }} 심사</h2>
          <span v-if="current?.review_state" class="tag" :class="current.review_state === 'stale' ? 'warn' : ''">{{ reviewLabels[current.review_state] }}</span></div>
        <p v-if="current?.publication_state === 'unpublished'" class="muted">주간 지표가 게시되면 심사 상태를 확인할 수 있습니다.</p>
        <p v-else-if="current?.missing" class="muted">이 주에 해당 계정의 활동 행이 없습니다.</p>
        <p v-else-if="current?.is_final === false" class="muted">확정된 주부터 승인·보류를 기록할 수 있습니다.</p>
        <CreatorReview v-if="canReview(role)" :key="week" :author-id="authorId" :name="name" :week="week"
          :current="current?.missing ? null : current" :warnings="warnings.map(item => item.check_id)"
          @done="done" @conflict="refresh" />
        <p v-else class="muted">심사는 운영자와 관리자만 할 수 있습니다.</p>
      </article>
      <article class="panel stack">
        <div class="line">
          <h2>결정 기록</h2>
          <label>범위 <select v-model="allWeeks">
            <option :value="false">선택한 주</option><option :value="true">계정 전체</option>
          </select></label>
        </div>
        <small v-if="!canReview(role)">심사자와 메모는 운영자와 관리자에게 제공됩니다.</small>
        <p v-if="historyNotice" role="status">{{ historyNotice }}</p>
        <RequestStatus :busy="reviews.busy.value" :error="reviews.error.value" @retry="reviews.reload" />
        <small v-if="reviews.data.value && !history.length">아직 결정이 없습니다.</small>
        <div v-for="row in history" :key="row.id" class="stack decision">
          <div class="line"><span class="tag" :class="row.decision==='approved'?'ok':'warn'">
            {{ decisions[row.decision] }}{{ row.is_current?' · 현재 지표':'' }}
          </span>
            <small>{{ weekRange(row.week_start) }} · {{ when(row.created_at) }}</small></div>
          <small v-if="row.id === current?.latest_review_id && current?.review_state === 'stale'">심사 근거 변경</small>
          <small v-if="row.reviewer_id">심사자 {{ row.reviewer_label ? '@'+row.reviewer_label : '계정 '+row.reviewer_id }}</small>
          <p v-if="row.note">{{ row.note }}</p>
        </div>
        <button v-if="reviews.data.value?.next_cursor" type="button" @click="cursor = reviews.data.value.next_cursor">더 보기</button>
      </article>
    </div>
  </section>
</template>
<style scoped>
.grid {display:grid;gap:18px;grid-template-columns:repeat(2,minmax(0,1fr))}
@media(max-width:1050px){.grid{grid-template-columns:minmax(0,1fr)}}
.alert {color:#ad2436;font-weight:700}
.decision {gap:6px;padding-top:12px;border-top:1px solid var(--line)}
.decision p {overflow-wrap:anywhere}
</style>

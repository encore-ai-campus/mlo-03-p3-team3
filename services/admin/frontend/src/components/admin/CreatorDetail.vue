<script setup>
import { computed, inject, nextTick, onMounted, ref } from 'vue'
import { detailPath, useCreator } from '../../api/admin/creators'
import { display } from '../../views/admin/numbers'
import { when } from '../../views/admin/format'
import { canReview, change, checkLabel, decisions, percent, series, signed, trend, weekRange } from '../../views/admin/creators'
import RequestStatus from './RequestStatus.vue'
import SeriesPanel from './SeriesPanel.vue'
import CreatorReview from './CreatorReview.vue'

// 계정 한 명의 주별 추이(GET /api/admin/creators/{author_id}?weeks=12)와 고른 주의 심사.
const props = defineProps({
  authorId: { type: Number, required: true }, week: { type: String, required: true },
  // reviews가 null이면 아직 못 읽었거나 실패한 것이다. 빈 배열(결정 없음)과 구별한다.
  reviews: { type: Array, default: null }, reviewsBusy: Boolean, reviewsError: { type: String, default: '' },
  weekInfo: { type: Object, default: null },
})
const emit = defineEmits(['reviewed', 'retry-reviews'])
const title = ref(null)
// 목록에서 들어오면 제목으로 초점을 옮겨 화면이 바뀐 것을 알린다.
onMounted(() => nextTick(() => title.value?.focus()))
const warnings = computed(() => (props.weekInfo?.quality_warning?.checks || []).map(item => item.check_id))
const historyReady = computed(() => props.reviews != null && !props.reviewsError)
const role = inject('consoleRole', null)
const notify = inject('notify', () => {})
const { data, busy, error, reload } = useCreator(() => detailPath(props.authorId, 12))
// 계약에 기준 주 파라미터가 없어 최근 12주를 받는다. 고른 주가 더 최근이면 그 주까지 그린다.
const rows = computed(() => {
  if (!data.value) return []
  const last = data.value.weeks.at(-1)?.week_start
  return trend(data.value.weeks, last && last > props.week ? last : props.week)
})
const current = computed(() => rows.value.find(row => row.week_start === props.week) ?? { week_start: props.week, missing: true })
const name = computed(() => data.value?.author_nickname ? data.value.author_nickname + ' · @' + data.value.author_handle : '계정 ' + props.authorId)
const flags = computed(() => data.value?.weeks.at(-1) || {})
const history = computed(() => (props.reviews || []).filter(row => row.author_id === props.authorId)
  .toSorted((a, b) => b.created_at.localeCompare(a.created_at) || b.id - a.id))
const charts = computed(() => [
  ['쓴 글', '건', series(rows.value, row => row.post_count)],
  ['받은 노출', '회', series(rows.value, row => row.received_exposure_count)],
  ['반응률', '%', series(rows.value, row => percent(row.engagement_rate, 2))],
  ['팔로워 수', '명', series(rows.value, row => row.follower_count)],
])
function done(message) {
  notify(message)
  emit('reviewed')
}
</script>
<template>
  <section class="stack" aria-labelledby="creator-title">
    <div class="line">
      <div>
        <a :href="'#creators?week='+week">← 계정 목록</a>
        <h2 id="creator-title" ref="title" tabindex="-1">{{ name }}</h2>
      </div>
      <div class="tools">
        <span v-if="flags.is_virtual" class="tag" title="가상 회원도 실제 회원처럼 셉니다">가상 회원 · 참고</span>
        <span v-if="flags.is_suspended" class="tag warn">정지</span>
        <button @click="reload">새로고침</button>
      </div>
    </div>
    <RequestStatus :busy="busy" :error="error" @retry="reload" />
    <div v-if="warnings.length" class="panel stack" role="alert">
      <strong>데이터 품질 경고</strong>
      <span v-for="id in warnings" :key="id">{{ id }} · {{ checkLabel(id) }}</span>
    </div>
    <template v-if="data">
      <p v-if="!data.weeks.length" class="panel muted">최근 12주에 집계된 활동이 없습니다.</p>
      <template v-else>
        <div class="grid">
          <SeriesPanel v-for="[title, unit, points] in charts" :key="title" :title="title + ' 추이'" :unit="unit" :rows="points" :compare="false" />
        </div>
        <article class="panel stack">
          <div class="line"><h2>주별 수치</h2><small>KST 월요일 기준 · 지표 {{ data.metric_version || '—' }} · 활동이 없던 주는 기록 없음</small></div>
          <div class="scroll" tabindex="0" role="region" aria-label="계정 주별 수치 표"><table>
            <thead><tr><th>주</th><th>상태</th><th class="number">글</th><th class="number">노출</th><th class="number">열람</th><th class="number">본 회원</th>
              <th class="number">좋아요</th><th class="number">북마크</th><th class="number">댓글</th><th class="number">반응률</th><th class="number">4주 대비</th>
              <th class="number">팔로워 +</th><th class="number">팔로워 −</th><th class="number">팔로워 수</th><th class="number">숨긴 글</th><th class="number">제재</th></tr></thead>
            <tbody><tr v-for="row in rows.toReversed()" :key="row.week_start">
              <td>{{ weekRange(row.week_start) }}</td>
              <template v-if="row.missing"><td colspan="15" class="muted">기록 없음</td></template>
              <template v-else>
                <td><span class="tag" :class="row.is_final?'ok':'warn'">{{ row.is_final?'확정':'잠정' }}</span></td>
                <td class="number">{{ display(row.post_count) }}</td><td class="number">{{ display(row.received_exposure_count) }}</td>
                <td class="number">{{ display(row.received_view_count) }}</td><td class="number">{{ display(row.viewer_count) }}</td>
                <td class="number">{{ display(row.received_like_count) }}</td><td class="number">{{ display(row.received_bookmark_count) }}</td>
                <td class="number">{{ display(row.received_comment_count) }}</td>
                <td class="number">{{ row.engagement_rate==null?'노출 부족':percent(row.engagement_rate,2)+'%' }}</td>
                <td class="number">{{ change(row.engagement_change_ratio) }}</td>
                <td class="number">{{ signed(row.received_follow_count) }}</td>
                <td class="number">{{ row.lost_follower_count==null?'—':'−'+display(row.lost_follower_count) }}</td>
                <td class="number">{{ display(row.follower_count) }}</td>
                <td class="number" :class="{alert:row.hidden_post_count}">{{ display(row.hidden_post_count) }}</td>
                <td class="number" :class="{alert:row.sanction_count}">{{ display(row.sanction_count) }}</td>
              </template>
            </tr></tbody>
          </table></div>
        </article>
      </template>
      <div class="split">
        <article class="panel stack">
          <div class="line"><h2>{{ weekRange(week) }} 심사</h2>
            <span v-if="!current?.missing" class="tag" :class="current?.is_final?'ok':'warn'">{{ current?.is_final?'확정 주':'잠정 주' }}</span></div>
          <p v-if="current?.missing" class="muted">이 주에 집계된 활동이 없어 심사할 수 없습니다.</p>
          <!-- 권한 안내는 역할로만, 이력 대기 안내는 심사 가능한 역할 안에서만 보인다. -->
          <template v-else-if="canReview(role)">
            <CreatorReview :author-id="authorId" :name="name" :week="week" :final="current?.is_final"
              :ready="historyReady" :warnings="warnings" @done="done" />
            <small v-if="!historyReady">결정 기록을 확인한 뒤 심사할 수 있습니다.</small>
          </template>
          <p v-else class="muted">심사는 운영자와 관리자만 할 수 있습니다. 지표는 볼 수 있습니다.</p>
        </article>
        <article class="panel stack">
          <h2>이 주의 결정 기록</h2>
          <p v-if="reviewsError" role="alert">결정 기록을 불러오지 못했습니다. ({{ reviewsError }})
            <button @click="emit('retry-reviews')">다시 시도</button></p>
          <small v-else-if="reviews == null || reviewsBusy" role="status">결정 기록 확인 중…</small>
          <small v-else-if="!history.length">아직 결정이 없습니다.</small>
          <div v-for="(row, i) in history" :key="row.id" class="stack decision">
            <div class="line"><span class="tag" :class="row.decision==='approved'?'ok':'warn'">{{ decisions[row.decision] }}{{ i===0?' · 현재':'' }}</span>
              <small>{{ when(row.created_at) }} · 심사자 {{ row.reviewer_id }}</small></div>
            <p v-if="row.note">{{ row.note }}</p>
          </div>
        </article>
      </div>
    </template>
  </section>
</template>
<style scoped>
.grid {display:grid;gap:18px;grid-template-columns:repeat(2,minmax(0,1fr))}
@media(max-width:1050px){.grid{grid-template-columns:minmax(0,1fr)}}
.alert {color:#ad2436;font-weight:700}
.decision {gap:6px;padding-top:12px;border-top:1px solid var(--line)}
.decision p {overflow-wrap:anywhere}
</style>

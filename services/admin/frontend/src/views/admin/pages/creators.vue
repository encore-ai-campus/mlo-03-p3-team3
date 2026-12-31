<script setup>
import { computed, onUnmounted, ref, watch } from 'vue'
import RequestStatus from '../../../components/admin/RequestStatus.vue'
import MetricCards from '../../../components/admin/MetricCards.vue'
import CreatorDetail from '../../../components/admin/CreatorDetail.vue'
import { creatorId, listPath, useCreators } from '../../../api/admin/creators'
import { display } from '../numbers'
import { when } from '../format'
import { authorName, change, checkLabel, percent, reviewLabels, signed, sorts, weekOptions, weekRange, withPreview } from '../creators'

defineOptions({ name: 'ConsoleCreators' })
const closedWeeks = weekOptions(Date.now())
// 기준 주 없이 물으면 늘 받는 응답이라, 상세 화면에서도 미리 보기 주를 알 수 있다.
const probe = useCreators(() => listPath({ limit: 1 }), () => {})
const preview = computed(() => probe.data.value?.preview_week ?? null)
const weeks = computed(() => withPreview(closedWeeks, preview.value))
const params = () => new URLSearchParams(location.hash.split('?')[1] || '')
const hashWeek = () => weeks.value.includes(params().get('week')) ? params().get('week') : weeks.value[0]
const week = ref(hashWeek())
watch(preview, () => { week.value = hashWeek() })
const author = ref(creatorId(params().get('author')))
function sync() {
  week.value = hashWeek()
  author.value = creatorId(params().get('author'))
}
window.addEventListener('hashchange', sync)
onUnmounted(() => window.removeEventListener('hashchange', sync))
const link = values => '#creators?' + new URLSearchParams({ week: week.value, ...values })
watch(week, value => {
  if (params().get('week') !== value) {
    history.replaceState(null, '', link(author.value ? { author: author.value } : {}))
  }
})

const sort = ref('consistency')
const minActiveWeeks = ref(null)
const hideSanctioned = ref(false)
const cursors = ref([])
const positionNotice = ref('')
watch([week, sort, minActiveWeeks, hideSanctioned], () => {
  cursors.value = []
  positionNotice.value = ''
}, { flush: 'sync' })
const { data, busy, error, reload } = useCreators(() => author.value ? '' : listPath({
  week: week.value, sort: sort.value, minActiveWeeks: minActiveWeeks.value,
  hideSanctioned: hideSanctioned.value, cursor: cursors.value.at(-1),
}), () => {
  cursors.value = []
  positionNotice.value = '목록이 갱신되어 첫 페이지를 표시합니다.'
})
const missing = computed(() => data.value?.publication_state === 'unpublished')
const provisional = computed(() => data.value?.publication_state === 'provisional')
const applied = computed(() => data.value?.applied_filters)
const filterLabel = computed(() => {
  if (!applied.value) return ''
  const minimum = applied.value.min_active_weeks
  return (minimum ? '활동 ' + minimum + '주 이상' : '활동 주 제한 없음') +
    (applied.value.hide_sanctioned ? ' · 확인된 제재·정지 제외' : '')
})
const cards = computed(() => [
  { name: '집계된 계정', value: data.value?.summary?.author_count, unit: '명', hint: '그 주에 글을 썼거나 받은 활동이 있는 계정' },
  { name: '조건에 맞는 후보', value: data.value?.summary?.candidate_count, unit: '명', hint: filterLabel.value },
  { name: '승인', value: data.value?.summary?.approved_count, unit: '명', hint: '후보 중 현재 지표의 승인' },
  { name: '보류', value: data.value?.summary?.held_count, unit: '명', hint: '후보 중 현재 지표의 보류' },
])
</script>

<template>
  <section class="stack">
    <div class="panel tools controls">
      <label>주 <select v-model="week">
        <option v-for="w in weeks" :key="w" :value="w">{{ weekRange(w) }}{{ w === preview ? ' (마감 전 미리 보기)' : '' }}</option>
      </select></label>
      <template v-if="!author">
        <label>정렬 <select v-model="sort"><option v-for="[key, name] in sorts" :key="key" :value="key">{{ name }}순</option></select></label>
        <label>최근 8주 중 <select v-model="minActiveWeeks">
          <option :value="null">서버 기본값</option><option :value="0">전체</option>
          <option v-for="n in 8" :key="n" :value="n">{{ n }}주 이상 활동</option>
        </select></label>
        <label title="해당 주의 제재 또는 정지만 기준으로 삼습니다. 미상인 계정은 표시합니다.">
          <input v-model="hideSanctioned" type="checkbox"> 확인된 제재·정지 숨기기
        </label>
        <button type="button" @click="reload">새로고침</button>
      </template>
      <small>KST 월요일~일요일</small>
    </div>

    <CreatorDetail v-if="author" :key="author" :author-id="author" :week="week" />

    <template v-else>
      <p v-if="positionNotice" class="panel" role="status">{{ positionNotice }}</p>
      <RequestStatus :busy="busy" :error="error" @retry="reload" />
      <template v-if="data">
        <div class="panel line status" :class="{pending:provisional}">
          <div class="tools">
            <span class="tag" :class="data.is_final?'ok':'warn'">{{ missing?'미게시':provisional?'잠정 주':'확정 주' }}</span>
            <span>{{ weekRange(data.week_start) }}</span>
            <small v-if="!missing">집계 {{ when(data.computed_at) }} KST · 지표 {{ data.metric_version }}</small>
          </div>
          <small v-if="provisional">늦게 도착한 기록이 반영되고 품질 검사가 끝나면 확정됩니다.</small>
          <small v-if="data.week_start === preview">마감 전에 손으로 집계한 미리 보기입니다. 집계한 7일이 표시한 주와 다를 수 있고, 지난주 비교 값은 비어 있습니다.</small>
        </div>
        <div v-if="data.quality_warning?.checks?.length" class="panel stack" role="alert">
          <strong>데이터 품질 경고</strong>
          <span v-for="item in data.quality_warning.checks" :key="item.check_id">
            {{ item.check_id }} · {{ checkLabel(item.check_id) }}{{ item.status === 'error' ? ' (확인 실패)' : '' }}
          </span>
        </div>
        <p v-if="missing" class="panel muted">이 주는 아직 게시되지 않았습니다.</p>
        <template v-else>
          <MetricCards :items="cards" />
          <article class="panel stack">
            <div class="line"><h2>주간 계정 목록</h2><small>적용 조건 · {{ filterLabel }}</small></div>
            <p v-if="!data.summary.author_count" class="muted">이 주에 게시된 계정이 없습니다.</p>
            <p v-else-if="!data.items.length" class="muted">조건에 맞는 계정이 없습니다. 활동 주 수 조건을 낮춰 보세요.</p>
            <div v-else class="scroll" tabindex="0" role="region" aria-label="주간 계정 목록"><table>
              <thead><tr><th>계정</th><th class="number">꾸준함</th><th class="number">반응률</th><th class="number">4주 대비</th>
                <th class="number">연속 상승</th><th class="number">팔로워 순증</th><th class="number">팔로워 수</th><th class="number">글</th>
                <th>숨긴 글·제재</th><th>심사</th><th class="act">상세</th></tr></thead>
              <tbody><tr v-for="row in data.items" :key="row.author_id">
                <td><b>{{ authorName(row) }}</b> <span v-if="row.is_virtual" class="tag" title="가상 회원도 집계에 포함됩니다">가상</span>
                  <small v-else-if="row.is_virtual === null">가상 여부 미상</small></td>
                <td class="number">{{ row.active_week_count_8w }}/8주<small v-if="row.history_week_count<8"> · 이력 {{ row.history_week_count }}주</small></td>
                <td class="number">{{ row.engagement_rate==null?'노출 부족':percent(row.engagement_rate,2)+'%' }}</td>
                <td class="number">{{ change(row.engagement_change_ratio) }}</td>
                <td class="number">{{ row.engagement_up_streak_weeks }}주</td>
                <td class="number">{{ row.follower_net == null ? '미상' : signed(row.follower_net) }}</td>
                <td class="number">{{ row.follower_count == null ? '미상' : display(row.follower_count) }}</td>
                <td class="number">{{ row.post_count }}</td>
                <td><span v-if="row.hidden_post_count" class="tag warn">숨김 {{ row.hidden_post_count }}</span>
                  <span v-if="row.sanction_count" class="tag warn">제재 {{ row.sanction_count }}</span>
                  <span v-if="row.is_suspended" class="tag warn">정지</span>
                  <small v-if="row.sanction_count === null">제재 미상 </small>
                  <small v-if="row.is_suspended === null">정지 미상</small>
                  <small v-if="!row.hidden_post_count && row.sanction_count === 0 && row.is_suspended === false">없음</small></td>
                <td><span class="tag" :class="row.review_state==='approved'?'ok':row.review_state==='unreviewed'?'':'warn'">{{ reviewLabels[row.review_state] }}</span></td>
                <td class="act"><a class="open" :href="link({author: row.author_id})" :aria-label="authorName(row)+' 상세'">보기</a></td>
              </tr></tbody>
            </table></div>
            <div v-if="data.items.length" class="line"><small>{{ cursors.length+1 }} 페이지</small><div class="tools">
              <button type="button" :disabled="!cursors.length" @click="cursors.pop()">이전</button>
              <button type="button" :disabled="!data.next_cursor" @click="cursors.push(data.next_cursor)">다음</button>
            </div></div>
          </article>
        </template>
      </template>
    </template>
  </section>
</template>
<style scoped>
.controls {font-size:13px;color:#606674}
.controls label {white-space:nowrap}
.controls small {margin-left:auto}
.status.pending {border-color:#f3c98b;background:#fffaf2}
.open {display:inline-block;padding:4px 12px;border:1px solid #d2d7de;border-radius:8px;font-size:13px}
.open:hover {background:#edf3ff}
td .tag + .tag {margin-left:4px}
@media(max-width:850px){.controls small{margin-left:0}}
</style>

<script setup>
defineOptions({name:'ConsoleCreators'})
import { computed, onUnmounted, ref, watch } from 'vue'
import RequestStatus from '../../../components/admin/RequestStatus.vue'
import MetricCards from '../../../components/admin/MetricCards.vue'
import CreatorDetail from '../../../components/admin/CreatorDetail.vue'
import { listPath, mocked, reviewsPath, useCreatorReviews, useCreators } from '../../../api/admin/creators'
import { display } from '../numbers'
import { when } from '../format'
import { change, checkLabel, decisions, expectedFinal, followerNet, latestDecisions, percent, signed, sorts, weekOptions, weekRange } from '../creators'

// 화면 이름은 '계정 성장 분석', 내부 이름과 API는 설계대로 creators(author_id)다.
// 주와 상세 계정은 주소(#creators?week=…&author=…)에 둬서 뒤로 가기와 링크 공유가 되게 한다.
const now = Date.now()
const weeks = weekOptions(now)
const params = () => new URLSearchParams(location.hash.split('?')[1] || '')
const week = ref(weeks.includes(params().get('week')) ? params().get('week') : weeks[0])
const author = ref(Number(params().get('author')) || null)
function sync() {
  const q = params()
  if (weeks.includes(q.get('week'))) week.value = q.get('week')
  author.value = Number(q.get('author')) || null
}
window.addEventListener('hashchange', sync)
onUnmounted(() => window.removeEventListener('hashchange', sync))
const link = (values) => '#creators?' + new URLSearchParams({ week: week.value, ...values })
watch(week, value => { if (params().get('week') !== value) history.replaceState(null, '', link(author.value ? { author: author.value } : {})) })

const sort = ref('consistency')
const minActiveWeeks = ref(6)
const hideSanctioned = ref(false)
const cursors = ref([])
watch([week, sort, minActiveWeeks, hideSanctioned], () => { cursors.value = [] })
// 상세에서는 그 주의 잠정·확정과 품질 경고만 알면 돼서 한 행만 받는다.
const { data, busy, error, reload } = useCreators(() => author.value ? listPath({ week: week.value, limit: 1 }) : listPath({ week: week.value, sort: sort.value,
  minActiveWeeks: minActiveWeeks.value, hideSanctioned: hideSanctioned.value, cursor: cursors.value.at(-1) }))
const reviews = useCreatorReviews(() => reviewsPath(week.value))
const latest = computed(() => latestDecisions(reviews.data.value?.items))
const counts = computed(() => {
  const values = [...latest.value.values()]
  return { approved: values.filter(row => row.decision === 'approved').length, held: values.filter(row => row.decision === 'held').length }
})
const reviewHint = computed(() => reviews.error.value ? '결정 기록 조회 실패' : reviews.busy.value ? '결정 기록 확인 중' : '이 주의 현재 결정')
const missing = computed(() => data.value && !data.value.computed_at)
const provisional = computed(() => data.value ? !data.value.is_final : !expectedFinal(week.value, now))
const cards = computed(() => [
  { name: '집계된 계정', value: data.value?.summary?.author_count ?? null, unit: '명', hint: '그 주에 글을 썼거나 받은 활동이 있는 계정' },
  { name: '조건에 맞는 후보', value: data.value?.summary?.candidate_count ?? null, unit: '명', hint: '활동 ' + minActiveWeeks.value + '주 이상' + (hideSanctioned.value ? ' · 제재 제외' : '') },
  { name: '승인', value: reviews.data.value ? counts.value.approved : null, unit: '명', hint: reviewHint.value },
  { name: '보류', value: reviews.data.value ? counts.value.held : null, unit: '명', hint: reviewHint.value },
])
const label = row => row.author_nickname ? row.author_nickname + ' · @' + row.author_handle : '계정 ' + row.author_id
</script>
<template>
  <section class="stack">
    <p v-if="mocked" class="tag warn" role="note">개발용 모의 자료입니다(VITE_CREATOR_MOCK=1). 실제 집계가 아닙니다.</p>
    <div class="panel tools controls">
      <label>주 <select v-model="week">
        <option v-for="w in weeks" :key="w" :value="w">{{ weekRange(w) }}{{ expectedFinal(w, now) ? '' : ' · 잠정' }}</option>
      </select></label>
      <template v-if="!author">
        <label>정렬 <select v-model="sort"><option v-for="[key, name] in sorts" :key="key" :value="key">{{ name }}순</option></select></label>
        <label>최근 8주 중 <select v-model.number="minActiveWeeks">
          <option :value="0">전체</option><option v-for="n in [4,5,6,7,8]" :key="n" :value="n">{{ n }}주 이상 활동</option>
        </select></label>
        <label><input v-model="hideSanctioned" type="checkbox"> 제재·정지 계정 숨기기</label>
        <button @click="reload(); reviews.reload()">새로고침</button>
      </template>
      <small>KST 월요일~일요일 · 매주 월요일에 지난주는 잠정, 그 전 주는 확정</small>
    </div>

    <CreatorDetail v-if="author" :key="author" :author-id="author" :week="week" :reviews="reviews.data.value?.items ?? null"
      :reviews-busy="reviews.busy.value" :reviews-error="reviews.error.value" :week-info="data"
      @reviewed="reviews.reload" @retry-reviews="reviews.reload" />

    <template v-else>
      <RequestStatus :busy="busy" :error="error" @retry="reload" />
      <template v-if="data">
        <div class="panel line status" :class="{pending:provisional}">
          <div class="tools">
            <span class="tag" :class="missing?'warn':data.is_final?'ok':'warn'">{{ missing?'미집계':data.is_final?'확정 주':'잠정 주' }}</span>
            <span>{{ weekRange(week) }}</span>
            <small v-if="!missing">집계 {{ when(data.computed_at) }} KST · 지표 {{ data.metric_version || '—' }}</small>
          </div>
          <small v-if="provisional && !missing">잠정 주는 다음 월요일에 늦게 들어온 기록을 반영해 다시 계산합니다. 확정 전 결정은 신중히 내리세요.</small>
        </div>
        <div v-if="data.quality_warning?.checks?.length" class="panel stack" role="alert">
          <strong>데이터 품질 경고</strong>
          <span>아래 검사가 통과하지 않았습니다. 재검사 전까지 순위와 수치는 참고용입니다.</span>
          <span v-for="item in data.quality_warning.checks" :key="item.check_id">{{ item.check_id }} · {{ checkLabel(item.check_id) }}{{ item.severity==='critical'?' (중요)':'' }}</span>
        </div>
        <p v-if="missing" class="panel muted">이 주는 아직 집계되지 않았습니다. 월요일 집계가 끝나면 표시됩니다.</p>
        <template v-else>
          <MetricCards :items="cards" />
          <div v-if="reviews.error.value" class="panel line" role="alert">
            결정 기록을 불러오지 못했습니다. 심사 상태는 확인 전까지 표시하지 않습니다. ({{ reviews.error.value }})
            <button @click="reviews.reload">다시 시도</button>
          </div>
          <article class="panel stack">
            <div class="line"><h2>주간 계정 목록</h2>
              <small>가상 회원도 실제 회원처럼 셉니다(참고 표시). 보상은 자동으로 지급되지 않습니다.</small></div>
            <p v-if="!data.items.length" class="muted">조건에 맞는 계정이 없습니다. 활동 주 수 조건을 낮춰 보세요.</p>
            <div v-else class="scroll" tabindex="0" role="region" aria-label="주간 계정 목록"><table>
              <thead><tr><th>계정</th><th class="number">꾸준함</th><th class="number">반응률</th><th class="number">4주 대비</th>
                <th class="number">연속 상승</th><th class="number">팔로워 순증</th><th class="number">팔로워 수</th><th class="number">글</th>
                <th>숨긴 글·제재</th><th>심사</th><th class="act">상세</th></tr></thead>
              <tbody><tr v-for="row in data.items" :key="row.author_id">
                <td><b>{{ label(row) }}</b> <span v-if="row.is_virtual" class="tag" title="참고용, 거르지 않음">가상</span></td>
                <td class="number">{{ row.active_week_count_8w }}/8주<small v-if="row.history_week_count<8"> · 이력 {{ row.history_week_count }}주</small></td>
                <td class="number">{{ row.engagement_rate==null?'노출 부족':percent(row.engagement_rate,2)+'%' }}</td>
                <td class="number">{{ change(row.engagement_change_ratio) }}</td>
                <td class="number">{{ row.engagement_up_streak_weeks }}주</td>
                <td class="number">{{ signed(followerNet(row)) }}</td>
                <td class="number">{{ display(row.follower_count) }}</td>
                <td class="number">{{ row.post_count }}</td>
                <td><span v-if="row.hidden_post_count" class="tag warn">숨김 {{ row.hidden_post_count }}</span>
                  <span v-if="row.sanction_count" class="tag warn">제재 {{ row.sanction_count }}</span>
                  <span v-if="row.is_suspended" class="tag warn">정지</span>
                  <small v-if="!row.hidden_post_count && !row.sanction_count && !row.is_suspended">{{ row.sanction_count==null?'제재 미집계':'없음' }}</small></td>
                <td><span v-if="latest.get(row.author_id)" class="tag" :class="latest.get(row.author_id).decision==='approved'?'ok':'warn'">{{ decisions[latest.get(row.author_id).decision] }}</span>
                  <small v-else>{{ reviews.error.value ? '확인 실패' : reviews.data.value ? '미심사' : '확인 중' }}</small></td>
                <td class="act"><a class="open" :href="link({author: row.author_id})" :aria-label="label(row)+' 상세'">보기</a></td>
              </tr></tbody>
            </table></div>
            <div class="line"><small>{{ cursors.length+1 }} 페이지</small><div class="tools">
              <button :disabled="!cursors.length" @click="cursors.pop()">이전</button>
              <button :disabled="!data.next_cursor" @click="cursors.push(data.next_cursor)">다음</button>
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
p.tag {justify-self:start}
@media(max-width:850px){.controls small{margin-left:0}}
</style>

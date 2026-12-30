<script setup>
import ConsoleIcon from './ConsoleIcon.vue'
import { computed, inject, ref, watch } from 'vue'
import { reviewTopic, useTopics } from '../../api/admin/gaps'
import RequestStatus from './RequestStatus.vue'
import ReasonForm from './ReasonForm.vue'
import { label, tone } from '../../views/admin/format'
import { display } from '../../views/admin/numbers'

defineOptions({ name: 'ContentGaps' })
const role = inject('consoleRole')
const notify = inject('notify')
const analytics = computed(() => ['admin', 'analyst'].includes(role.value))
const canReview = computed(() => ['admin', 'operator'].includes(role.value))
const yesterday = new Date(Date.now() - 15 * 3600000).toISOString().slice(0, 10)
const day = ref(yesterday)
const chosen = ref(null)
const { data, busy, error, reload } = useTopics(day, analytics)
const states = { empty: '글 없음', protected: '소수 작성자 보호', missing: '원천 미집계', available: '집계 완료' }
const percent = value => value == null ? '—' : display(Math.round(value * 1000) / 10) + '%'
const known = row => ['empty', 'available'].includes(row.content_state)
function steps(row) {
  const list = []
  if (known(row) && row.review_status !== 'approved') list.push(['approved', '승인'])
  if (row.review_status !== 'held') list.push(['held', '보류'])
  return list
}
watch(day, () => { chosen.value = null })

function refresh(message) {
  chosen.value = null
  notify(message)
  reload()
}
async function save(row, status, reason) {
  try {
    await reviewTopic(row, status, reason)
  } catch (err) {
    if ([404, 409].includes(err.status)) refresh('심사 대상이 바뀌었습니다. 목록에서 다시 선택해 주세요.')
    throw err
  }
}
</script>
<template>
  <section class="panel stack">
    <div class="line">
      <h2>검색 수요와 공개 글</h2>
      <div class="tools">
        <label>기준일 <input v-model="day" type="date" :max="yesterday" required></label>
        <button class="with-icon" :disabled="!day || busy" @click="reload"><ConsoleIcon name="refresh" />새로고침</button>
      </div>
    </div>
    <p class="muted">한국 시간 하루에 회원 5명 이상이 찾은 승인 검색어를 최대 100개까지 표시합니다.
      공개 글 수를 확인할 수 없는 주제는 보류만 가능합니다.</p>
    <RequestStatus :busy="busy" :error="error" @retry="reload" />
    <p v-if="!day" role="alert">기준일을 선택해 주세요.</p>
    <p v-else-if="data && !data.items.length" class="muted">이 날짜에는 표시할 주제가 없습니다.</p>
    <div v-else-if="data" class="scroll">
      <table>
        <thead><tr>
          <th>주제</th>
          <template v-if="analytics">
            <th class="number">검색 수</th><th class="number">공개 글</th>
            <th class="number">글당 검색</th><th class="number">전일 대비</th><th class="number">무결과율</th>
          </template>
          <th v-else>공개 글 집계</th>
          <th>심사 상태</th><th v-if="canReview" class="act">심사</th>
        </tr></thead>
        <tbody>
          <template v-for="row in data.items" :key="row.id">
            <tr>
              <td class="word">{{ row.term }}</td>
              <template v-if="analytics">
                <td class="number" data-label="검색 수">{{ display(row.searches) }}</td>
                <td class="number" data-label="공개 글">{{ known(row) ? display(row.posts) : states[row.content_state] }}</td>
                <td class="number" data-label="글당 검색">{{ display(row.search_to_post_ratio) }}</td>
                <td class="number" data-label="전일 대비">{{ percent(row.growth_rate) }}</td>
                <td class="number" data-label="무결과율">{{ percent(row.zero_rate) }}</td>
              </template>
              <td v-else>{{ states[row.content_state] }}</td>
              <td><span class="tag" :class="tone(row.review_status)">
                {{ row.review_status === 'held' ? '보류' : label(row.review_status) }}
              </span></td>
              <td v-if="canReview" class="act">
                <button v-if="steps(row).length" :aria-expanded="chosen === row.id"
                  :aria-label="row.term + ' 심사'" @click="chosen = chosen === row.id ? null : row.id">
                  {{ chosen === row.id ? '닫기' : '심사' }}
                </button>
              </td>
            </tr>
            <tr v-if="canReview && chosen === row.id">
              <td :colspan="analytics ? 8 : 4">
                <div class="review stack">
                  <strong>{{ row.term }} · 글감 심사</strong>
                  <small>검색어 심사에는 영향을 주지 않습니다. 사유에는 개인정보를 적지 마세요.</small>
                  <ReasonForm :steps="steps(row)" :run="(status, reason) => save(row, status, reason)" @done="refresh" />
                </div>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
    <small v-if="analytics">같은 날 작성한 공개 글의 태그를 기준으로 비교합니다.
      글이 없으면 검색 수로 순위를 정하고, 계산할 수 없는 값은 —로 표시합니다.</small>
  </section>
</template>
<style scoped>
.word, .review {white-space:normal;overflow-wrap:anywhere}
.word {min-width:110px;max-width:220px}
.review {max-width:min(480px, 70vw);padding:8px 0}
@media(max-width:760px) {
  .ops .scroll table {white-space:normal}
  .ops .scroll :is(tbody, tr, td) {display:block;height:auto;width:auto;text-align:left}
  thead {display:none}
  .ops .scroll tr {padding:8px 0;border-bottom:1px solid var(--line)}
  .ops .scroll td {padding:5px 0;border:0}
  .ops .scroll td.number {display:flex;justify-content:space-between}
  .ops .scroll td.number::before {content:attr(data-label);color:var(--muted)}
  .word {font-weight:700;max-width:none}
}
</style>

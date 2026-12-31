<script setup>
import { computed } from 'vue'
import { barWidth, compareText, countText, creativeName, dayText, leader, missingDays, settleText, wonText } from '../campaign'
import AdThumb from './AdThumb.vue'

// 소재마다 한 줄. 클릭·팔로우·좋아요 막대를 같은 자리에 놓아 위아래로 견준다.
const props = defineProps({ analysis: { type: Object, required: true }, first: { type: String, required: true }, last: { type: String, required: true } })
const emit = defineEmits(['retry'])
const COLUMNS = { clicks: '클릭', follows: '팔로우', likes: '좋아요' }
const items = computed(() => props.analysis.items ?? [])
const missing = computed(() => missingDays(props.analysis))
const settle = computed(() => settleText(props.analysis, props.last))
// 옛 응답에는 팔로우와 좋아요가 나뉘어 있지 않아 전환 수를 대신 그린다.
const columns = computed(() => items.value.some(row => row.follows != null) ? COLUMNS : { clicks: '클릭', conversions: '전환' })
const best = computed(() => Object.fromEntries(Object.keys(columns.value).map(key => [key, leader(items.value, key)])))
</script>
<template>
  <article class="compare">
    <h2>소재 비교</h2>
    <p class="sub">광고를 누른 회원이 7일 안에 팔로우나 좋아요를 했는지 봐요. 실제 회원만 세고, 오늘은 빼요.</p>
    <p v-if="analysis.state === 'unconfigured'" class="quiet">소재 비교는 준비하고 있어요. 자료가 연결되면 소재마다 팔로우와 좋아요를 견줄 수 있어요.</p>
    <div v-else-if="analysis.state === 'unavailable'" class="alert" role="alert">소재 비교 자료를 읽지 못했어요. <button class="btn line" @click="emit('retry')">다시 시도</button></div>
    <p v-else-if="analysis.state === 'missing'" class="quiet">이 기간에는 집계된 자료가 없어요.<template v-if="analysis.since"> 자료는 {{ dayText(analysis.since) }}부터 있어요.</template><template v-else> 하루가 끝나면 다음 날 아침에 집계해요.</template></p>
    <template v-else>
      <p v-if="analysis.since > first" class="sub">{{ dayText(analysis.since) }}부터 집계했어요. 그 전의 광고는 들어 있지 않아요.</p>
      <p v-if="missing.length" class="quiet">{{ missing.map(dayText).slice(0, 5).join(', ') }}{{ missing.length > 5 ? ` 등 ${missing.length}일` : '' }} 자료가 빠져 있어 실제보다 적게 보여요.</p>
      <p v-if="!items.length" class="quiet">집계된 날에 실제 회원에게 나간 광고가 없어요.</p>
      <template v-else>
        <p v-if="compareText(items)" class="summary">{{ settle ? '지금까지 ' : '' }}{{ compareText(items) }}</p>
        <p v-if="settle" class="settle"><span class="st wait">집계 중</span> {{ settle }}</p>
        <ul>
          <li v-for="row in items" :key="row.creative_id">
            <div class="head">
              <AdThumb :src="row.image_url || ''" :name="creativeName(row)" />
              <div><h3>{{ creativeName(row) }}</h3><p class="tags"><span class="st" :class="row.final ? 'end' : 'wait'">{{ row.final ? '확정' : '집계 중' }}</span><span v-if="row.fatigue?.review" class="st no">소재를 바꿀 때</span></p></div>
            </div>
            <div class="body">
              <dl class="bars num" :style="{ '--count': Object.keys(columns).length }">
                <div v-for="(label, key) in columns" :key="key" :class="{ best: best[key] === row }">
                  <dt>{{ label }}<b v-if="best[key] === row">가장 많음</b></dt>
                  <dd>{{ countText(row[key]) }}</dd>
                  <span class="bar" aria-hidden="true"><i :style="{ width: barWidth(items, key, row) }"></i></span>
                </div>
              </dl>
              <dl class="facts num">
                <div><dt>전환율</dt><dd>{{ row.cvr == null ? '-' : row.cvr + '%' }}</dd></div>
                <div><dt>가상 광고비</dt><dd>{{ row.spend == null ? '기록 없음' : wonText(row.spend) }}</dd></div>
                <div><dt>전환당 가상 비용</dt><dd>{{ wonText(row.cpa) }}</dd></div>
              </dl>
              <p v-if="row.invalid_clicks" class="sub num">클릭 {{ countText(row.invalid_clicks) }}회는 위 숫자와 광고비에서 뺐어요.<template v-if="row.repeat_clicks"> 그중 {{ countText(row.repeat_clicks) }}회는 같은 회원이 30초 안에 거듭 누른 클릭이에요.</template></p>
              <p v-if="row.fatigue?.review" class="why">같은 회원에게 네 번째 보일 때부터 제대로 본 비율이 처음보다 {{ row.fatigue.drop_pct }}% 낮아졌어요. 사진이나 문구를 바꿔 보세요.</p>
              <p v-else-if="row.fatigue === null" class="sub">자료가 모자라 소재를 바꿀 때인지는 아직 판단하지 않았어요.</p>
              <div v-if="row.campaign_id" class="actions">
                <a class="btn" :class="{ pri: row.fatigue?.review }" :href="`#/ads/${row.campaign_id}/creative/${row.creative_id}`" :aria-label="creativeName(row) + ' 소재 고치기'">소재 고치기</a>
                <a class="btn" :href="`#/ads/${row.campaign_id}/budget`" :aria-label="creativeName(row) + ' 예산 고치기'">예산 고치기</a>
              </div>
              <div v-else class="actions"><a class="btn" href="#/ads">광고 목록에서 고치기</a></div>
            </div>
          </li>
        </ul>
        <p class="sub note">전환은 광고를 누른 뒤 7일 안에 팔로우나 좋아요를 한 클릭이에요. 둘 다 했으면 먼저 한 행동 하나만 세요. 금액은 모두 가상 금액이라 실제로 결제되지 않아요.</p>
      </template>
    </template>
  </article>
</template>
<style scoped>
.compare { margin-top: 48px; }
.quiet { margin-top: 16px; padding: 16px; border-radius: 8px; background: #f5f5f5; }
.alert { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; margin-top: 16px; }
.alert .btn { color: black; }
.summary { margin-top: 20px; font-size: 18px; font-weight: 700; letter-spacing: -.3px; }
.settle { margin-top: 8px; }
.settle .st { margin-right: 6px; }
ul { margin-top: 20px; border-top: 1px solid var(--line); }
li { display: grid; grid-template-columns: 260px minmax(0, 1fr); gap: 14px 32px; padding: 24px 0; border-bottom: 1px solid var(--line); }
.body { display: grid; gap: 14px; min-width: 0; }
.head { display: flex; align-items: flex-start; gap: 14px; }
.head > div { min-width: 0; }
h3 { font-size: 15px; }
.tags { display: flex; flex-wrap: wrap; gap: 2px 12px; margin-top: 4px; }
.bars { display: grid; grid-template-columns: repeat(var(--count), minmax(0, 1fr)); gap: 20px; }
.bars dt { display: flex; flex-wrap: wrap; gap: 0 8px; color: var(--muted); font-size: 13px; }
.bars b { color: var(--blue-dark); }
.bars dd { font-size: 26px; font-weight: 700; line-height: 1.3; }
.bar { display: block; height: 8px; margin-top: 4px; border-radius: 4px; background: var(--soft); overflow: hidden; }
.bar i { display: block; height: 100%; border-radius: 4px; background: #9a9a9a; }
.best .bar i { background: var(--blue); }
.facts { display: flex; flex-wrap: wrap; gap: 4px 24px; }
.facts div { display: flex; gap: 8px; }
.facts dt { color: var(--muted); }
.facts dd { font-weight: 700; }
.actions { display: flex; flex-wrap: wrap; gap: 8px; }
.note { margin-top: 14px; font-size: 13px; }
@media (max-width: 860px) {
  li { grid-template-columns: minmax(0, 1fr); }
  .bars { gap: 12px; }
}
</style>

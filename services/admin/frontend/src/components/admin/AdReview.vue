<script setup>
import { computed, inject, ref, watch } from 'vue'
import { api } from '../../api/admin/session'
import { decisions, REVIEW } from '../../views/admin/ads'
import { named } from '../../views/admin/audit'
import { label, tone, when } from '../../views/admin/format'
import ReviewForm from './ReviewForm.vue'

// locked: 심사 권한이 없는 사람에게는 내용만 보여 준다.
const props = defineProps({ item: { type: Object, required: true }, locked: Boolean })
const emit = defineEmits(['done'])
const steps = computed(() => decisions(props.item.review_status))
const role = inject('consoleRole', null)
const history = ref(null)
const message = ref('')
const open = ref(false)
watch(() => props.item.id, () => {
  open.value = false
  history.value = null
  message.value = ''
})
async function showHistory(event) {
  open.value = event.target.open
  if (!open.value) return
  const id = props.item.id
  history.value = null
  message.value = '확인 중…'
  try {
    const [audit, counts] = await Promise.all([
      api('admin/audit?target_type=ad_creative&target_id=' + id + '&limit=5'),
      api('admin/ad-creatives/' + id + '/related-reports'),
    ])
    if (id === props.item.id) history.value = { items: audit.items, counts }
  } catch {
    if (id === props.item.id) message.value = '조회 실패 · 닫았다가 다시 열어 주세요.'
  }
}
const LINKS = { site: '사이트·프로젝트', shop: '쇼핑', recruit: '채용', event: '이벤트·예약' }
const RULES = { M02: '금칙어', M03: '링크' }

const review = (decision, reason) => api(`admin/ad-creatives/${props.item.id}/review`, {
  method: 'PATCH', body: { decision, review_version: props.item.version, reason },
})
</script>
<template>
  <div class="creative">
    <figure>
      <figcaption><span><b>{{ item.advertiser_name }}</b><small>@{{ item.advertiser_handle }} · 광고</small></span>
        <span class="tag" :class="tone(item.review_status)">{{ REVIEW[item.review_status] }}</span></figcaption>
      <img v-if="item.image_url" :src="item.image_url" :alt="item.headline">
      <div class="copy"><b>{{ item.headline }}</b><p>{{ item.body }}</p></div>
      <a v-if="item.landing_url" class="visit" :href="item.landing_url" target="_blank" rel="noopener noreferrer"><small>누르면 여는 주소</small>{{ item.landing_url }}</a>
      <p v-else class="visit"><small>누르면</small>{{ item.post_title ? `게시글 #${item.landing_post_id} ${item.post_title}` : '광고주 프로필' }}</p>
    </figure>
    <dl>
      <div v-if="item.link_type"><dt>유형</dt><dd>{{ LINKS[item.link_type] ?? item.link_type }}</dd></div>
      <div><dt>대상</dt><dd>{{ item.use_interest ? '관심사를 고른 회원' : '모든 회원' }}</dd></div>
      <div><dt>기간</dt><dd>{{ item.days }}일</dd></div>
      <div><dt>신청</dt><dd>{{ when(item.created_at) }}</dd></div>
      <div v-if="!item.enabled" class="wide"><dt>켜짐</dt><dd>광고주가 꺼 두었습니다.</dd></div>
      <div v-if="item.review_note" class="wide"><dt>심사 의견</dt><dd>{{ item.review_note }}</dd></div>
    </dl>
    <p v-if="item.post_status && item.post_status !== 'active'" class="notice">연결된 게시글이 {{ label(item.post_status) }} 상태입니다.</p>
    <p v-if="item.detected.length" class="notice">탐지 규칙에 걸린 문구가 있습니다: {{ item.detected.map(rule => RULES[rule.rule_code] ?? rule.rule_code).join(', ') }}</p>
    <details v-if="['admin', 'operator'].includes(role)" :open="open" @toggle="showHistory">
      <summary>관련 신고와 최근 변경 이력</summary>
      <div v-if="history" class="history">
        <p class="counts"><span>광고주 계정 신고 <b>{{ history.counts.account }}건</b></span><span v-if="history.counts.post != null">연결 게시글 신고 <b>{{ history.counts.post }}건</b></span></p>
        <small>처리하지 않은 신고 수입니다. 이 소재에 직접 들어온 신고는 아닙니다.</small>
        <p v-if="!history.items.length" class="muted">변경 이력이 없습니다.</p>
        <ul v-else>
          <li v-for="entry in history.items" :key="entry.id"><small>{{ when(entry.created_at) }} · {{ entry.actor || '—' }}</small>{{ named(entry.action) }} · {{ entry.reason || '사유 없음' }}</li>
        </ul>
      </div>
      <p v-else class="history muted">{{ message }}</p>
    </details>
    <small v-if="locked && steps.length">심사는 관리자와 운영자만 할 수 있습니다.</small>
    <ReviewForm v-else-if="steps.length" :steps="steps" :run="review" @done="name => emit('done', `'${item.headline}' 소재를 ${name}했습니다.`)" />
    <small v-else>작성 중이거나 반려한 소재는 광고주가 고쳐서 다시 내면 새로 심사합니다.</small>
  </div>
</template>
<style scoped>
.creative { display: grid; gap: 12px; min-width: 0; }
figure { margin: 0; overflow: hidden; border: 1px solid var(--line); border-radius: 12px; }
figcaption { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 14px; border-bottom: 1px solid var(--line); }
figcaption > span:first-child { display: grid; min-width: 0; }
img { display: block; width: 100%; height: 200px; object-fit: contain; background: #f7f8fa; }
.copy { padding: 12px 14px; }
.copy p { white-space: pre-line; }
.visit { display: grid; margin: 0; padding: 10px 14px; border-top: 1px solid var(--line); background: #f7f8fa; overflow-wrap: anywhere; }
a.visit { color: var(--accent); }
a.visit:hover { text-decoration: underline; }
dl { margin: 0; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px 16px; }
dl div { display: grid; grid-template-columns: 44px minmax(0, 1fr); }
dl .wide { grid-column: 1 / -1; grid-template-columns: 72px minmax(0, 1fr); }
dt { color: var(--muted); font-size: 13px; }
dd { margin: 0; }
.notice { margin: 0; padding: 10px 12px; border-radius: 8px; color: #904305; background: #fff0da; }
details { border: 1px solid var(--line); border-radius: 8px; }
summary { padding: 9px 12px; cursor: pointer; color: var(--muted); font-size: 13px; }
details[open] summary { border-bottom: 1px solid var(--line); }
.history { display: grid; gap: 8px; margin: 0; padding: 12px; }
.counts { display: flex; flex-wrap: wrap; gap: 6px 16px; margin: 0; }
ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
li small { display: block; }
</style>

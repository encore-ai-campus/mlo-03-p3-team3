<script setup>
import { computed, inject, ref } from 'vue'
import { api } from '../../api/admin/session'
import { useSubmit } from '../../api/admin/submit'
import { CAMPAIGN, FLOW, approveCreatives, deliveryCheck, flowStep, pendingCreatives, shortBalance, targetText, won } from '../../views/admin/ads'
import { tone, when } from '../../views/admin/format'
import AdReview from './AdReview.vue'
import CreditForm from './CreditForm.vue'
import ReviewForm from './ReviewForm.vue'

// 광고 하나를 심사부터 송출까지 한자리에서 처리한다. 저절로 열리는 것은 다음 단계의 화면뿐이다.
const props = defineProps({ item: { type: Object, required: true } })
const emit = defineEmits(['changed', 'next'])
const role = inject('consoleRole', null)
const notify = inject('notify', () => {})
// 서버는 관리자와 운영자의 심사만 받는다. 광고관리자는 보기만 한다.
const canReview = computed(() => ['admin', 'operator'].includes(role?.value))
const row = ref(props.item)
const error = ref('')
const path = 'admin/ad-campaigns/' + props.item.id
const order = Object.keys(FLOW)
const now = computed(() => flowStep(row.value))
// 직접 고른 단계. 한 단계를 끝내면 비워서 지금 할 단계가 열리게 한다.
const picked = ref(null)
const shown = computed(() => picked.value ?? (now.value === 'closed' ? null : now.value))
const state = step => now.value === 'closed' ? 'closed'
  : order.indexOf(step) < order.indexOf(now.value) || (step === 'delivery' && check.value.done && now.value === 'delivery') ? 'done'
    : step === now.value ? 'now' : 'wait'
const STATE = { done: '완료', now: '지금', wait: '대기', closed: '닫힘' }
const waiting = computed(() => pendingCreatives(row.value))
const ready = computed(() => row.value.groups.some(group => group.status === 'active' &&
  group.creatives.some(creative => creative.enabled && creative.review_status === 'approved')))
const check = computed(() => deliveryCheck(row.value, when(row.value.starts_at)))

// 잔액 금액은 광고주를 볼 수 있는 역할에게만 보인다. 나머지는 충분한지만 안다.
const balance = ref(null)
const paid = ref(0)
async function loadBalance() {
  if (!['admin', 'ad_manager'].includes(role?.value)) return
  try {
    balance.value = (await api('admin/advertisers/' + row.value.advertiser_id)).balance
  } catch {
    balance.value = null
  }
}
loadBalance()

async function refresh(message) {
  if (message) notify(message)
  error.value = ''
  try {
    row.value = await api(path)
    picked.value = null
    loadBalance()
    emit('changed')
  } catch (err) {
    error.value = err.message
  }
}
const review = (decision, reason) => api(path + '/review', { method: 'PATCH', body: { decision, reason } })

// 모두 승인. 실패한 소재는 이유와 함께 남기고 성공한 것은 그대로 둔다.
const { busy, submit } = useSubmit()
const failed = ref([])
const approveAll = () => submit(async () => {
  const result = await approveCreatives(waiting.value, api)
  failed.value = result.failed
  await refresh(result.done.length ? `소재 ${result.done.length}개를 승인했습니다.` : '')
})
function credited(message) {
  paid.value++
  refresh(message)
}
</script>
<template>
  <div class="stack">
    <div><h3>{{ row.name }}</h3><p>{{ row.advertiser_name }} · @{{ row.advertiser_handle }}</p></div>
    <p class="tools"><span class="tag" :class="tone(row.review_status)">심사 {{ CAMPAIGN[row.review_status] }}</span><span class="tag" :class="tone(row.delivery_status)">{{ CAMPAIGN[row.delivery_status] }}</span>
      <small>{{ when(row.starts_at) }} ~ {{ when(row.ends_at) }} · 하루 {{ won(row.daily_budget) }}, 전체 {{ won(row.total_budget) }}</small></p>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="now === 'closed'" class="warn note">{{ CAMPAIGN[row.review_status] }} 상태라 더 처리할 것이 없습니다.<template v-if="row.review_note"> 심사 의견: {{ row.review_note }}</template></p>
    <ol>
      <li v-for="(name, step, index) in FLOW" :key="step" :class="state(step)">
        <button class="step" :aria-expanded="shown === step" :disabled="state(step) === 'wait'" @click="picked = shown === step ? null : step">
          <i aria-hidden="true">{{ index + 1 }}</i><b>{{ name }}</b><span class="tag" :class="{ ok: state(step) === 'done', quiet: ['wait', 'closed'].includes(state(step)) }">{{ STATE[state(step)] }}</span>
        </button>
        <div v-if="shown === step" class="stack body">
          <template v-if="step === 'creative'">
            <template v-for="group in row.groups" :key="group.id">
              <p class="group"><b>{{ group.name || '그룹 #' + group.id }}</b> {{ targetText(group.targets) }}<template v-if="group.status !== 'active'">, 꺼짐</template></p>
              <template v-for="creative in group.creatives" :key="creative.id + '-' + creative.version + creative.review_status">
                <AdReview :item="creative" :locked="!canReview" @done="refresh" />
              </template>
            </template>
            <p v-if="!row.groups.length" class="muted">아직 대상과 소재가 없습니다.</p>
            <div v-if="failed.length" class="warn note" role="alert">
              <p>승인하지 못한 소재 {{ failed.length }}개</p>
              <p v-for="item in failed" :key="item.id">'{{ item.name }}' · {{ item.reason }}</p>
            </div>
            <template v-if="canReview && waiting.length > 1">
              <p class="muted">위 소재 {{ waiting.length }}개의 그림, 문구, 연결 주소를 모두 확인한 뒤 누르세요. 반려는 소재마다 이유를 적어 따로 합니다.</p>
              <button class="primary" :disabled="busy" @click="approveAll">대기 중인 소재 {{ waiting.length }}개 모두 승인</button>
            </template>
          </template>
          <template v-else-if="step === 'campaign'">
            <template v-if="row.review_status === 'PENDING'">
              <p v-if="!canReview" class="muted">심사는 관리자와 운영자만 할 수 있습니다.</p>
              <p v-else-if="!ready" class="muted">승인된 소재가 없어 반려만 할 수 있습니다.</p>
              <ReviewForm v-if="canReview" :steps="ready ? [['approved', '승인'], ['rejected', '반려']] : [['rejected', '반려']]" :run="review" @done="name => refresh(`'${row.name}' 캠페인을 ${name}했습니다.`)" />
            </template>
            <p v-else>캠페인을 {{ CAMPAIGN[row.review_status] }}했습니다.</p>
          </template>
          <template v-else-if="step === 'credit'">
            <p><span class="tag" :class="shortBalance(row) ? 'warn' : 'ok'">{{ shortBalance(row) ? '부족' : '충분함' }}</span>
              <template v-if="balance != null"> 남은 잔액 <b>{{ won(balance) }}</b> (가상 금액)</template>
              <template v-else> 클릭 두 번의 비용({{ won(2 * row.bid_amount) }})을 기준으로 봅니다.</template></p>
            <CreditForm v-if="role === 'admin'" :key="paid" :advertiser-id="row.advertiser_id" @done="credited" />
            <p v-else-if="shortBalance(row)" class="warn note">크레딧은 관리자만 지급할 수 있습니다. 관리자에게 요청해 주세요.</p>
          </template>
          <template v-else>
            <p><b>{{ check.text }}</b></p>
            <p v-for="block in check.blocks" :key="block.reason" class="warn note line">막힌 이유 · {{ block.reason }}
              <button v-if="block.step" @click="picked = block.step">{{ FLOW[block.step] }} 단계로 가기</button>
              <small v-else>광고주가 고쳐야 합니다.</small></p>
            <div class="tools">
              <button @click="refresh()">다시 확인</button>
              <button v-if="check.done" class="primary" @click="emit('next')">다음 광고</button>
            </div>
          </template>
        </div>
      </li>
    </ol>
    <button v-if="now === 'closed'" class="primary" @click="emit('next')">다음 광고</button>
  </div>
</template>
<style scoped>
ol { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
li { border: 1px solid var(--line); border-radius: 10px; }
li.now { border-color: var(--accent); }
.step { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 44px; padding: 8px 12px; border: 0; background: none; text-align: left; }
.step i { display: grid; place-items: center; width: 22px; height: 22px; border-radius: 50%; background: #e6eaf0; font-style: normal; font-size: 12px; font-weight: 700; }
.now .step i { background: var(--accent); color: white; }
.done .step i { background: #13745c; color: white; }
.step b { flex: 1; }
.tag.quiet { color: var(--muted); background: #f0f2f5; }
.wait .step b { color: var(--muted); }
.body { padding: 4px 12px 14px; }
.group { padding-top: 12px; border-top: 1px solid var(--line); }
.note { padding: 10px 12px; border-radius: 8px; }
</style>

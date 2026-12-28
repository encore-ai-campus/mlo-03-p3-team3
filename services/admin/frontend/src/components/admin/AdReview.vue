<script setup>
import { computed, ref } from 'vue'
import { api } from '../../api/admin/session'
import { decisions, REVIEW } from '../../views/admin/ads'
import { label, tone, when } from '../../views/admin/format'

const props = defineProps({ item: { type: Object, required: true } })
const emit = defineEmits(['done'])
const steps = computed(() => decisions(props.item.review_status))
const note = ref('')
const error = ref('')
const busy = ref(false)
const RULES = { M02: '금칙어', M03: '링크' }

async function decide(decision, name) {
  if (busy.value) return
  if (decision !== 'approved' && !note.value.trim()) {
    error.value = `${name}하는 이유를 적어 주세요. 광고주에게 그대로 보입니다.`
    return
  }
  busy.value = true
  error.value = ''
  try {
    await api(`admin/ad-creatives/${props.item.id}/review`, {
      method: 'PATCH', body: { decision, version: props.item.version, note: note.value },
    })
    emit('done', `'${props.item.headline}' 광고를 ${name}했습니다.`)
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <figure>
    <figcaption><b>{{ item.advertiser_name }}</b><small>@{{ item.advertiser_handle }}, 광고</small></figcaption>
    <img v-if="item.image_url" :src="item.image_url" :alt="item.headline">
    <div class="copy"><b>{{ item.headline }}</b><p>{{ item.body }}</p></div>
  </figure>
  <dl>
    <div><dt>상태</dt><dd><span class="tag" :class="tone(item.review_status)">{{ REVIEW[item.review_status] }}</span></dd></div>
    <div><dt>누르면</dt><dd>{{ item.post_title ? `게시글 #${item.landing_post_id} ${item.post_title}` : '광고주 프로필' }}</dd></div>
    <div><dt>대상</dt><dd>{{ item.use_interest ? '태그에 관심 있는 회원' : '모든 회원' }}</dd></div>
    <div><dt>기간</dt><dd>{{ item.days }}일</dd></div>
    <div><dt>신청</dt><dd>{{ when(item.created_at) }}</dd></div>
    <div v-if="item.review_note"><dt>심사 의견</dt><dd>{{ item.review_note }}</dd></div>
  </dl>
  <p v-if="item.post_status && item.post_status !== 'active'" class="notice">연결된 게시글이 {{ label(item.post_status) }} 상태입니다.</p>
  <p v-if="item.detected.length" class="notice">탐지 규칙에 걸린 문구가 있습니다: {{ item.detected.map(rule => RULES[rule.rule_code] ?? rule.rule_code).join(', ') }}</p>
  <form v-if="steps.length" class="stack" @submit.prevent>
    <label>광고주에게 보일 이유
      <textarea v-model="note" rows="3" maxlength="300" :placeholder="steps[0][0] === 'approved' ? '반려할 때는 꼭 적어 주세요.' : '중단하는 이유를 적어 주세요.'"></textarea>
    </label>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="tools">
      <button v-for="[key, name] in steps" :key="key" type="button" :class="key === 'approved' ? 'primary' : 'danger'" :disabled="busy" @click="decide(key, name)">{{ name }}</button>
    </div>
  </form>
  <small v-else>반려한 광고는 광고주가 고쳐서 다시 내면 새로 심사합니다.</small>
</template>
<style scoped>
figure { margin: 0; overflow: hidden; border: 1px solid var(--line); border-radius: 12px; }
figcaption { display: grid; padding: 10px 14px; border-bottom: 1px solid var(--line); }
img { display: block; width: 100%; height: 200px; object-fit: contain; background: #f7f8fa; }
.copy { padding: 12px 14px; }
.copy p { white-space: pre-line; }
dl { margin: 0; display: grid; gap: 8px; }
dl div { display: grid; grid-template-columns: 72px minmax(0, 1fr); }
dt { color: var(--muted); }
dd { margin: 0; }
.notice { padding: 10px 12px; border-radius: 8px; color: #904305; background: #fff0da; }
label { display: grid; gap: 6px; font-weight: 500; }
textarea { width: 100%; }
.tools button { flex: 1; }
</style>

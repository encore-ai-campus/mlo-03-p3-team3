<script setup>
import { ref } from 'vue'
import { changeState, createCampaign, createCreative, createGroup, editCampaign, editCreative, editGroup, targetingOptions } from '../api'
import { dayEnd, dayStart, lastDays } from '../campaign'
import AdPreview from '../components/AdPreview.vue'
import CampaignForm from '../components/CampaignForm.vue'
import CreativeForm from '../components/CreativeForm.vue'
import GroupForm from '../components/GroupForm.vue'

const emit = defineEmits(['created', 'expired'])
const options = ref(null)
const campaign = ref({ name: '', start: lastDays(1).until, end: lastDays(1, Date.now() + 6 * 86400000).until, daily_budget: 10000, total_budget: 70000 })
const group = ref({ name: '기본 그룹', audience: 'all', interest_ids: [] })
const creative = ref({ headline: '', body: '', landing_url: '', media_id: null, image_url: '' })
const busy = ref(false)
const uploading = ref(false)
const error = ref('')
// 중간에 실패해도 다시 누르면 이미 만든 것은 고쳐 쓴다.
const made = {}

async function load() {
  error.value = ''
  try {
    options.value = await targetingOptions()
  } catch (err) {
    fail(err)
  }
}
load()
function fail(err) {
  if (err.status === 401) emit('expired')
  else error.value = err.message
}
async function save(event) {
  const submit = event.submitter?.value !== 'draft'
  busy.value = true
  error.value = ''
  try {
    const { name, start, end, daily_budget, total_budget } = campaign.value
    const plan = { name, starts_at: dayStart(start), ends_at: dayEnd(end), daily_budget, total_budget }
    if (made.campaign) await editCampaign(made.campaign, plan)
    else made.campaign = (await createCampaign(plan)).campaign_id
    const people = group.value.audience === 'interest' ? group.value.interest_ids : []
    if (group.value.audience === 'interest' && !people.length) throw new Error('관심사를 하나 이상 골라 주세요.')
    const target = { name: group.value.name, targeting: { interest_ids: people, placements: ['FEED'] } }
    if (made.group) await editGroup(made.group, target)
    else made.group = (await createGroup(made.campaign, target)).group_id
    const { headline, body, landing_url, media_id } = creative.value
    const copy = { name: headline, headline, body, landing_url, media_id }
    if (made.creative) await editCreative(made.creative, copy)
    else made.creative = (await createCreative(made.group, copy)).creative_id
    if (submit) await changeState(made.campaign, 'submit')
    emit('created')
    location.hash = '#/ads/' + made.campaign
  } catch (err) {
    fail(err)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <section>
    <h1>새 광고 만들기</h1>
    <p class="sub">운영팀이 승인하면 시작하는 날부터 바로 나가요.</p>
    <div v-if="!options && error" class="alert" role="alert">{{ error }} <button class="btn line" @click="load">다시 시도</button></div>
    <div v-else-if="!options" class="skeleton" role="status" aria-label="불러오는 중"></div>
    <form v-else @submit.prevent="save">
      <div class="steps">
        <section><h2>기간과 예산</h2><CampaignForm v-model="campaign" :price="options.cpc_amount" /></section>
        <section><h2>대상</h2><GroupForm v-model="group" :interests="options.interests" /></section>
        <section><h2>광고 내용</h2><CreativeForm v-model="creative" @expired="emit('expired')" @uploading="uploading = $event" /></section>
        <p v-if="error" class="alert" role="alert">{{ error }}</p>
        <div class="buttons">
          <button class="btn pri" value="submit" :disabled="busy || uploading">{{ busy ? '저장하는 중…' : '심사 요청' }}</button>
          <button class="btn" value="draft" :disabled="busy || uploading">저장만 하기</button>
          <a class="btn line" href="#/ads">취소</a>
        </div>
      </div>
      <aside><h2>미리 보기</h2><AdPreview :image="creative.image_url" :headline="creative.headline" :body="creative.body" /></aside>
    </form>
  </section>
</template>
<style scoped>
.skeleton { height: 420px; margin-top: 28px; }
form { display: grid; grid-template-columns: minmax(0, 560px) 300px; justify-content: space-between; gap: 48px; margin-top: 28px; }
.steps { display: grid; gap: 32px; }
.steps section { padding-bottom: 32px; border-bottom: 1px solid var(--line); }
h2 { font-size: 18px; margin-bottom: 16px; }
aside { position: sticky; top: 36px; align-self: start; }
.buttons { display: flex; flex-wrap: wrap; gap: 8px; }
@media (max-width: 960px) { form { grid-template-columns: minmax(0, 1fr); } aside { position: static; max-width: 360px; } }
</style>

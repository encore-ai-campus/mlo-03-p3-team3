<script setup>
import { computed, ref } from 'vue'
import { createCreative, createGroup, editCreative, editGroup } from '../api'
import { audienceText, changed } from '../campaign'
import AdThumb from './AdThumb.vue'
import CreativeForm from './CreativeForm.vue'
import EditDialog from './EditDialog.vue'
import GroupForm from './GroupForm.vue'

const props = defineProps({ campaignId: { type: Number, required: true }, groups: { type: Array, required: true }, interests: { type: Array, required: true }, editable: { type: Boolean, default: false } })
const emit = defineEmits(['changed', 'failed', 'expired'])
const REVIEW = { DRAFT: ['심사 전', 'wait'], PENDING: ['검토 중', 'wait'], APPROVED: ['승인됨', 'on'], REJECTED: ['승인되지 않음', 'no'], SUSPENDED: ['운영팀이 중단함', 'no'] }
const names = computed(() => Object.fromEntries(props.interests.map(row => [row.id, row.name])))
const editing = ref(null)
const form = ref(null)
const uploading = ref(false)
const busy = ref(false)
const title = (group, index) => group.name || `그룹 ${index + 1}`

function openGroup(group) {
  const now = group?.targeting ?? { interest_ids: [] }
  const audience = now.tags?.length ? 'keep' : now.interest_ids.length ? 'interest' : 'all'
  form.value = { name: group?.name ?? '', audience, interest_ids: [...now.interest_ids] }
  editing.value = { kind: 'group', row: group, before: JSON.parse(JSON.stringify(form.value)) }
}
function openCreative(group, row) {
  form.value = { headline: row?.headline ?? '', body: row?.body ?? '', landing_url: row?.landing_url ?? '', media_id: row?.media_id ?? null, image_url: row?.image_url ?? '' }
  editing.value = { kind: 'creative', group, row, before: { ...form.value } }
}
async function save() {
  const { kind, group, row, before } = editing.value
  if (kind === 'group') {
    const { name, audience, interest_ids } = form.value
    if (audience === 'interest' && !interest_ids.length) throw new Error('관심사를 하나 이상 골라 주세요.')
    const targeting = { interest_ids: audience === 'interest' ? interest_ids : [], placements: ['FEED'] }
    if (!row) await createGroup(props.campaignId, { name, targeting })
    else {
      const moved = audience !== before.audience || (audience === 'interest' && 'interest_ids' in changed(form.value, before))
      const body = { ...(name !== before.name && { name }), ...(moved && { targeting }) }
      if (Object.keys(body).length) await editGroup(row.group_id, body)
    }
  } else {
    const copy = row ? changed(form.value, before) : { ...form.value }
    delete copy.image_url
    if (!row) await createCreative(group.group_id, { name: copy.headline, ...copy })
    else if (Object.keys(copy).length) await editCreative(row.creative_id, copy)
  }
  emit('changed', '저장했어요')
}
async function toggle(edit, id, enabled) {
  busy.value = true
  try {
    await edit(id, { enabled })
    emit('changed', ...(enabled ? ['켰어요'] : ['껐어요', '다시 켤 때까지 나가지 않아요.']))
  } catch (err) {
    if (err.status === 401) emit('expired')
    else emit('failed', err.message)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <section>
    <header><h2>대상과 광고 내용</h2><button v-if="editable" class="btn line" @click="openGroup()">그룹 추가</button></header>
    <article v-for="(group, index) in groups" :key="group.group_id" class="box">
      <header>
        <div><h3>{{ title(group, index) }}<span v-if="!group.enabled" class="off">꺼짐</span></h3><p class="sub">{{ audienceText(group.targeting, names) }}에게 보여요</p></div>
        <div v-if="editable" class="row">
          <button class="btn" @click="openGroup(group)">고치기</button>
          <button class="btn" :disabled="busy" @click="toggle(editGroup, group.group_id, !group.enabled)">{{ group.enabled ? '끄기' : '켜기' }}</button>
        </div>
      </header>
      <ul>
        <li v-for="row in group.creatives" :key="row.creative_id">
          <AdThumb :src="row.image_url || ''" :name="row.headline" />
          <div class="text">
            <strong>{{ row.headline }}</strong><span v-if="!row.enabled" class="off">꺼짐</span>
            <p>{{ row.body }}</p>
            <p class="sub">누르면 <a v-if="row.landing_url" :href="row.landing_url" target="_blank" rel="noopener noreferrer">{{ row.landing_url }}</a><template v-else>{{ row.post_title ?? '내 프로필' }}</template></p>
            <p v-if="row.review_note && ['REJECTED', 'SUSPENDED'].includes(row.review_status)" class="why"><strong>이유</strong> {{ row.review_note }}</p>
          </div>
          <span class="st" :class="REVIEW[row.review_status][1]">{{ REVIEW[row.review_status][0] }}</span>
          <div v-if="editable" class="row">
            <button class="btn" @click="openCreative(group, row)">고치기</button>
            <button class="btn" :disabled="busy" @click="toggle(editCreative, row.creative_id, !row.enabled)">{{ row.enabled ? '끄기' : '켜기' }}</button>
          </div>
        </li>
      </ul>
      <p v-if="!group.creatives.length" class="sub none">아직 광고 내용이 없어요.</p>
      <button v-if="editable" class="btn line add" @click="openCreative(group)">광고 내용 추가</button>
    </article>
    <p v-if="!groups.length" class="sub none">아직 대상이 없어요. 그룹을 추가해 누구에게 보일지 정하세요.</p>
    <EditDialog
      v-if="editing" :key="editing.kind + (editing.row ? 'edit' : 'new')" :save="save" :blocked="uploading"
      :title="(editing.kind === 'group' ? '그룹' : '광고 내용') + (editing.row ? ' 고치기' : ' 추가')"
      :note="editing.kind === 'group' ? '대상을 바꾸면 심사를 다시 받아야 나가요.' : '내용을 바꾸면 심사를 다시 받아야 나가요.'"
      @close="editing = null" @expired="emit('expired')">
      <GroupForm v-if="editing.kind === 'group'" v-model="form" :interests="interests" :kept="editing.before.audience === 'keep' ? audienceText(editing.row.targeting, names) : ''" />
      <CreativeForm v-else v-model="form" :post-title="editing.row?.landing_type === 'post' ? editing.row.post_title ?? '삭제된 글' : ''" :profile="editing.row?.landing_type === 'profile'" @expired="emit('expired')" @uploading="uploading = $event" />
    </EditDialog>
  </section>
</template>
<style scoped>
header { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
h3 { font-size: 15px; }
.box { margin-top: 14px; }
.row { display: flex; gap: 8px; }
.off { margin-left: 8px; padding: 2px 8px; border-radius: 6px; background: var(--soft); color: var(--muted); font-size: 12px; font-weight: 500; }
li { display: grid; grid-template-columns: auto minmax(0, 1fr) auto auto; align-items: center; gap: 8px 16px; padding: 16px 0; border-bottom: 1px solid var(--soft); }
.text p { white-space: pre-line; }
.text a { text-decoration: underline; text-underline-offset: 3px; }
.why { margin-top: 8px; }
.none { padding: 16px 0 4px; }
.add { margin-top: 16px; }
@media (max-width: 760px) {
  .box { padding: 16px; }
  li { grid-template-columns: auto minmax(0, 1fr); align-items: start; }
  li .st, li .row { grid-column: 2; }
}
</style>

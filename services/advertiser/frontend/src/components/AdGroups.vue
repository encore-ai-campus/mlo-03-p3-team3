<script setup>
import { computed, ref } from 'vue'
import { createCreative, createGroup, editCreative, editGroup } from '../api'
import { adType, audienceText, changed, creativeForm, creativeOf, targetingOf } from '../campaign'
import AdThumb from './AdThumb.vue'
import CreativeForm from './CreativeForm.vue'
import EditDialog from './EditDialog.vue'
import GroupForm from './GroupForm.vue'
import { useTask } from '../task'

const props = defineProps({ campaignId: { type: Number, required: true }, groups: { type: Array, required: true }, interests: { type: Array, required: true }, editable: { type: Boolean, default: false } })
const emit = defineEmits(['changed', 'failed', 'expired'])
const REVIEW = { DRAFT: ['심사 전', 'wait'], PENDING: ['검토 중', 'wait'], APPROVED: ['승인됨', 'on'], REJECTED: ['승인되지 않음', 'no'], SUSPENDED: ['운영팀이 중단함', 'no'] }
const names = computed(() => Object.fromEntries(props.interests.map(row => [row.id, row.name])))
const editing = ref(null)
const form = ref(null)
const uploading = ref(false)
const { busy, run } = useTask(emit, err => emit('failed', err.message))
const title = (group, index) => group.name || `그룹 ${index + 1}`

function openGroup(group) {
  const now = group?.targeting ?? { interest_ids: [] }
  const audience = now.tags?.length ? 'tag' : now.interest_ids.length ? 'interest' : 'all'
  form.value = { name: group?.name ?? '', audience, interest_ids: [...now.interest_ids], tags: [...(now.tags ?? [])] }
  editing.value = { kind: 'group', row: group, before: JSON.parse(JSON.stringify(form.value)) }
}
function openCreative(group, row) {
  form.value = creativeForm(row)
  editing.value = { kind: 'creative', group, row, before: { ...form.value } }
}
function openById(id) {
  const group = props.groups.find(item => item.creatives.some(row => row.creative_id === id))
  if (group) openCreative(group, group.creatives.find(row => row.creative_id === id))
  return Boolean(group)
}
defineExpose({ openById })
async function save() {
  const { kind, group, row, before } = editing.value
  if (kind === 'group') {
    const { name } = form.value
    const targeting = targetingOf(form.value)
    if (!row) await createGroup(props.campaignId, { name, targeting })
    else {
      const moved = Object.keys(changed(targeting, targetingOf(before))).length
      const body = { ...(name !== before.name && { name }), ...(moved && { targeting }) }
      if (Object.keys(body).length) await editGroup(row.group_id, body)
    }
  } else {
    const copy = row ? changed(creativeOf(form.value), creativeOf(before)) : creativeOf(form.value)
    if (!row) await createCreative(group.group_id, { name: copy.headline, ...copy })
    else if (Object.keys(copy).length) await editCreative(row.creative_id, copy)
  }
  emit('changed', '저장했어요')
}
const toggle = (edit, id, enabled) => run(async () => {
  await edit(id, { enabled })
  emit('changed', ...(enabled ? ['켰어요'] : ['껐어요', '다시 켤 때까지 나가지 않아요.']))
})
</script>
<template>
  <section>
    <header><h2>대상과 광고 내용</h2><button v-if="editable" class="btn line" @click="openGroup()">그룹 추가</button></header>
    <article v-for="(group, index) in groups" :key="group.group_id" class="box">
      <header class="target">
        <div><p class="sub kind">보여줄 대상</p><h3>{{ title(group, index) }}<span v-if="!group.enabled" class="off">꺼짐</span></h3><p class="sub">{{ audienceText(group.targeting, names) }}에게 보여요</p></div>
        <div v-if="editable" class="row">
          <button class="btn line" @click="openGroup(group)">대상 고치기</button>
          <button class="btn line" :disabled="busy" @click="toggle(editGroup, group.group_id, !group.enabled)">{{ group.enabled ? '그룹 끄기' : '그룹 켜기' }}</button>
        </div>
      </header>
      <div class="ads">
        <header><h4>광고 내용 <span class="sub num">{{ group.creatives.length }}개</span></h4><button v-if="editable" class="btn line" @click="openCreative(group)">광고 내용 추가</button></header>
        <ul>
          <li v-for="row in group.creatives" :key="row.creative_id">
            <AdThumb :src="row.image_url || ''" :name="row.headline" />
            <div class="text">
              <strong>{{ row.headline }}</strong><span v-if="row.landing_type !== 'post'" class="off">{{ adType(row).label }}</span><span v-if="!row.enabled" class="off">꺼짐</span>
              <p>{{ row.body }}</p>
              <p class="sub">누르면 <a v-if="row.landing_url" :href="row.landing_url" target="_blank" rel="noopener noreferrer">{{ row.landing_url }}</a><template v-else>{{ row.post_title ?? '내 프로필' }}</template></p>
              <p v-if="row.review_note && ['REJECTED', 'SUSPENDED'].includes(row.review_status)" class="why"><strong>이유</strong> {{ row.review_note }}</p>
            </div>
            <span class="st" :class="REVIEW[row.review_status][1]">{{ REVIEW[row.review_status][0] }}</span>
            <div v-if="editable" class="row">
              <button class="btn" @click="openCreative(group, row)">내용 고치기</button>
              <button class="btn" :disabled="busy" @click="toggle(editCreative, row.creative_id, !row.enabled)">{{ row.enabled ? '광고 끄기' : '광고 켜기' }}</button>
            </div>
          </li>
        </ul>
        <p v-if="!group.creatives.length" class="sub none">아직 광고 내용이 없어요.</p>
      </div>
    </article>
    <p v-if="!groups.length" class="sub none">아직 대상이 없어요. 그룹을 추가해 누구에게 보일지 정하세요.</p>
    <EditDialog
      v-if="editing" :key="editing.kind + (editing.row ? 'edit' : 'new')" :save="save" :blocked="uploading"
      :title="(editing.kind === 'group' ? '그룹' : '광고 내용') + (editing.row ? ' 고치기' : ' 추가')"
      :note="editing.kind === 'group' ? '대상을 바꾸면 심사를 다시 받아야 나가요.' : '내용을 바꾸면 심사를 다시 받아야 나가요.'"
      @close="editing = null" @expired="emit('expired')">
      <GroupForm v-if="editing.kind === 'group'" v-model="form" :interests="interests" @expired="emit('expired')" />
      <CreativeForm v-else v-model="form" :post-title="editing.row?.landing_type === 'post' ? editing.row.post_title ?? '삭제된 글' : ''" @expired="emit('expired')" @uploading="uploading = $event" />
    </EditDialog>
  </section>
</template>
<style scoped>
header { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
h3 { font-size: 15px; }
h4 { margin: 0; font-size: 14px; }
.box { margin-top: 14px; padding: 0; overflow: hidden; }
.target, .ads > header { align-items: center; }
.target { padding: 16px 24px; border-bottom: 1px solid var(--line); background: #f7f7f7; }
.kind { font-size: 12px; }
.ads { padding: 16px 24px 8px; }
.row { display: flex; gap: 8px; }
.off { margin-left: 8px; padding: 2px 8px; border-radius: 6px; background: var(--soft); color: var(--muted); font-size: 12px; font-weight: 500; }
li { display: grid; grid-template-columns: auto minmax(0, 1fr) auto auto; align-items: center; gap: 8px 16px; padding: 16px 0; border-bottom: 1px solid var(--soft); }
li:last-child { border-bottom: 0; }
.text p { white-space: pre-line; }
.text a { text-decoration: underline; text-underline-offset: 3px; }
.why { margin-top: 8px; }
.none { padding: 16px 0 4px; }
@media (max-width: 760px) {
  .target { padding: 16px; }
  .ads { padding: 16px 16px 8px; }
  li { grid-template-columns: auto minmax(0, 1fr); align-items: start; }
  li .st, li .row { grid-column: 2; }
}
</style>

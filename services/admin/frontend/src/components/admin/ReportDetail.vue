<script setup>
import { onMounted, ref } from 'vue'
import { api } from '../../api/admin/session'
import { label, when } from '../../views/admin/format'
import ActionForm from './ActionForm.vue'

const props = defineProps({ report:{ type:Object, required:true } })
const emit = defineEmits(['changed', 'refresh', 'assigned'])
const incident = ref(null)
const busy = ref(false)
const error = ref('')
const action = ref('')
const path = id => 'admin/incidents/' + id

async function load(url, options) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    incident.value = await api(url, options)
    if (options?.method) emit('assigned')
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = false
  }
}

function review() {
  if (!incident.value) return load('admin/reports/' + props.report.id + '/review', {method:'POST'})
  return load(path(incident.value.id), {method:'PATCH', body:{assignee:'me',status:'in_review'}})
}

onMounted(() => {
  if (props.report.incident_id) load(path(props.report.incident_id))
})
</script>

<template>
  <p class="muted">{{ label(report.target_type) }} #{{ report.target_id }} · {{ when(report.created_at) }} 접수</p>
  <p v-if="error" role="alert">{{ error }}</p>
  <p v-if="busy" role="status">처리 중…</p>
  <template v-if="incident">
    <h3>사건 #{{ incident.id }} · {{ label(incident.status) }}</h3>
    <p v-for="row in incident.reports" :key="row.id">
      {{ label(row.reason_code) }} · {{ row.detail || '추가 설명 없음' }}
    </p>
    <p v-if="incident.changed" class="tag warn">탐지 이후 원문이 수정됐습니다. 이 사건은 기각만 가능합니다.</p>
    <div v-else-if="!incident.content_preview.masked" class="panel">
      <strong>{{ incident.content_preview.title }}</strong>
      <p class="content">{{ incident.content_preview.content }}</p>
    </div>
    <p v-else-if="incident.content_preview.status === 'deleted'">원문이 삭제됐거나 접근할 수 없습니다.</p>
    <button v-else :disabled="busy" @click="load(path(incident.id)+'?reveal=true')">
      원문 보기 · 열람 기록 남김
    </button>
    <p v-for="row in incident.actions" :key="row.created_at">
      {{ when(row.created_at) }} · {{ label(row.action) }} · {{ row.reason }}
    </p>
    <template v-if="incident.status === 'in_review'">
      <template v-if="incident.mine">
        <label>검토 결과
          <select v-model="action">
            <option disabled value="">조치 선택</option>
            <option v-if="!incident.changed && incident.content_preview.status === 'active' && incident.target_type!=='user'" value="hide">콘텐츠 숨김</option>
            <option v-if="!incident.changed && incident.content_preview.status!=='deleted'" value="warn">경고</option>
            <option value="dismiss">사건 기각</option>
          </select>
        </label>
        <ActionForm v-if="action" :key="action" :target="action === 'dismiss' ? 'incident' : incident.target_type"
          :id="action === 'dismiss' ? incident.id : incident.target_id" :incident="incident.id"
          :action="action" @changed="emit('changed', $event)" />
      </template>
      <p v-else>다른 담당자가 검토 중입니다.</p>
    </template>
  </template>
  <p v-else-if="!report.incident_id">{{ label(report.reason_code) }} · 검토를 시작하면 담당자로 배정됩니다.</p>
  <button v-if="incident?.status === 'open' || (!report.incident_id && !incident)"
    class="primary" :disabled="busy" @click="review">내가 검토 시작</button>
  <button v-if="error" @click="emit('refresh','목록을 다시 확인해 주세요.')">목록 갱신</button>
</template>

<style scoped>
.content {white-space:pre-wrap;max-height:25vh;overflow:auto}
select {margin-left:8px}
</style>

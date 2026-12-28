<script setup>
import { ref, computed, nextTick } from 'vue'
import { useResource } from '../../api/admin/resource'
import { api } from '../../api/admin/session'
import { label, tone, when } from '../../views/admin/format'
import RequestStatus from './RequestStatus.vue'

const props = defineProps({
  path:{type:String,required:true}, columns:{type:Object,required:true},
  statuses:Array, placeholder:String, keyField:{type:String,default:'id'},
  queryField:{type:String,default:'q'},
  title:{type:String,required:true}, filter:{type:String,default:'status'},
  inline:Boolean, labels:{type:Object,default:()=>({})},
})
const named = value => props.labels[value] ?? label(value)
const query = ref('')
const applied = ref('')
const status = ref('')
const history = ref([])
const selected = ref(null)
const detailError = ref('')
const notice = ref('')
const detail = ref(null)
const loading = ref(false)
function clear() {
  revision++
  selected.value=null
  loading.value=false
  detailError.value=''
}
const params = computed(() => {
  const values = new URLSearchParams({limit:'12'})
  if (applied.value) values.set(props.queryField, applied.value)
  if (status.value) values.set(props.filter, status.value)
  if (history.value.length) values.set('cursor', history.value.at(-1))
  return 'admin/' + props.path + '?' + values
})
const {data,error,busy,reload} = useResource(() => params.value)
function search() {
  clear()
  applied.value = query.value.trim()
  history.value = []
  notice.value = ''
}
function display(field,value) {
  if (field.endsWith('_at')) return when(value)
  if (['status','review_status','delivery_status','role','action','reason_code','target_type'].includes(field)) return named(value)
  if (field === 'served') return value.toLocaleString('ko-KR')
  return value ?? '—'
}
let revision = 0
async function open(row) {
  const current = ++revision
  detailError.value = ''
  selected.value = null
  notice.value = ''
  loading.value=true
  detail.value?.focus()
  if (window.innerWidth<=1050) detail.value?.scrollIntoView({block:'start'})
  try {
    const item = props.inline ? row : await api('admin/' + props.path + '/' + encodeURIComponent(row[props.keyField]))
    if (current === revision) selected.value = item
  } catch (err) {
    if (current === revision) detailError.value = err.message
  } finally { if (current === revision) loading.value=false }
}
async function changed(message) {
  notice.value = message
  clear()
  history.value = []
  await nextTick()
  await reload()
}
</script>
<template>
  <section class="stack">
    <form class="tools" @submit.prevent="search">
      <input v-if="placeholder" v-model="query" :placeholder="placeholder" :aria-label="placeholder" maxlength="80" type="search">
      <select v-if="statuses" v-model="status" :aria-label="title+' 필터'" @change="search">
        <option value="">전체</option>
        <option v-for="key in statuses" :key="key" :value="key">{{ named(key) }}</option>
      </select>
      <button v-if="placeholder" class="primary" type="submit">검색</button>
      <button type="button" @click="reload">새로고침</button>
    </form>
    <div v-if="notice" role="status" class="panel">{{ notice }}</div>
    <RequestStatus :busy="busy" :error="error" @retry="reload" />
    <div class="split">
    <div v-if="data" class="panel stack">
      <p v-if="!data.items.length" class="muted">조건에 맞는 결과가 없습니다.</p>
      <div v-else class="scroll"><table>
        <thead><tr><th v-for="(name,field) in columns" :key="field" :class="{number:field==='served'}">{{ name }}</th><th class="act">상세</th></tr></thead>
        <tbody><tr v-for="row in data.items" :key="row.id" :class="{picked:row.id===selected?.id}">
          <td v-for="(name,field) in columns" :key="field" :data-title="name" :class="{number:field==='served'}">
            <span :class="['status','review_status','delivery_status'].includes(field) ? ['tag',tone(row[field])] : ''">{{ display(field,row[field]) }}</span>
          </td>
          <td class="act"><button :aria-label="title+' '+row.id+' 상세'" @click="open(row)">보기</button></td>
        </tr></tbody>
      </table></div>
      <div class="line"><small>{{ history.length+1 }} 페이지</small><div class="tools">
        <button :disabled="!history.length" @click="clear(); history.pop()">이전</button>
        <button :disabled="!data.next_cursor" @click="clear(); history.push(data.next_cursor)">다음</button>
      </div></div>
    </div>
    <article ref="detail" class="panel stack side" tabindex="-1" aria-labelledby="detail-title">
      <div class="line"><h2 id="detail-title">{{ title }} 상세</h2>
        <button v-if="selected || detailError" @click="clear">닫기</button></div>
      <p v-if="detailError" role="alert">{{ detailError }}</p>
      <slot v-else-if="selected" :key="selected.id" :item="selected" :changed="changed" :reload="reload" />
      <p v-else class="muted" role="status">{{ loading?'상세 정보 확인 중…':'목록에서 확인할 항목을 선택하세요.' }}</p>
    </article>
    </div>
  </section>
</template>
<style scoped>
td {max-width:320px;overflow:hidden;text-overflow:ellipsis}
.picked {background:#f0f5ff}
.side {overflow-wrap:anywhere}
@media(min-width:1051px){.side{position:sticky;top:16px;max-height:94vh;overflow:auto}}
@media(max-width:1050px){.side:focus-within{scroll-margin-top:16px}}
input {flex:1;min-width:150px}
@media (max-width:660px) {
  form input {flex-basis:100%}
  thead {position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
  table,tbody {display:block}
  tr {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;padding:16px 0}
  tr + tr {border-top:1px solid var(--line)}
  tr:first-child {padding-top:0}
  .ops td {display:block;width:auto;height:auto;max-width:none;padding:0;border:0;text-align:left}
  td::before {content:attr(data-title);display:block;font-size:12px;color:var(--muted);margin-bottom:3px}
  td:last-child {justify-self:end;align-self:center}
  td:last-child::before {display:none}
  td:last-child button {min-width:84px}
}
</style>

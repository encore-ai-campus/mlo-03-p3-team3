<script setup>
import { ref, computed, inject, nextTick, unref, watch } from 'vue'
import { useResource } from '../../api/admin/resource'
import { api } from '../../api/admin/session'
import { label, tone, when } from '../../views/admin/format'
import { pageCount } from '../../views/admin/numbers'
import ConsoleIcon from './ConsoleIcon.vue'
import ListPager from './ListPager.vue'
import RequestStatus from './RequestStatus.vue'

const props = defineProps({
  path:{type:String,required:true}, columns:{type:Object,required:true},
  statuses:Array, placeholder:String, keyField:{type:String,default:'id'},
  queryField:{type:String,default:'q'},
  title:{type:String,required:true}, filter:{type:String,default:'status'},
  inline:Boolean, labels:{type:Object,default:()=>({})},
  // 상세를 열어 표가 좁아지면 숨기는 열
  extras:{type:Array,default:()=>[]},
})
const SIZE = 10
const NUMBERS = ['served','clicks','click_rate','spend','used']
const named = value => props.labels[value] ?? label(value)
const query = ref('')
const applied = ref('')
const status = ref('')
const page = ref(1)
const selected = ref(null)
const detailError = ref('')
const notify = inject('notify', () => {})
const detail = ref(null)
const loading = ref(false)
function clear() {
  revision++
  selected.value=null
  loading.value=false
  detailError.value=''
}
const params = computed(() => {
  const values = new URLSearchParams({limit:SIZE,page:page.value})
  if (applied.value) values.set(props.queryField, applied.value)
  if (status.value) values.set(props.filter, status.value)
  return 'admin/' + props.path + '?' + values
})
const {data,error,busy,reload} = useResource(() => params.value)
// 페이지를 넘기는 동안 앞 목록을 남겨 화면이 접혔다 펴지지 않게 한다.
const shown = ref(null)
watch(() => unref(data), value => {
  if (!value) return
  // 마지막 페이지의 항목을 모두 처리했으면 남아 있는 마지막 페이지로 옮긴다.
  if (!value.items.length && value.total) page.value = pageCount(value.total, SIZE)
  else shown.value = value
}, {immediate:true})
const opened = computed(() => Boolean(selected.value || detailError.value || loading.value))
const visible = computed(() => Object.fromEntries(
  Object.entries(props.columns).filter(([field]) => !opened.value || !props.extras.includes(field))))
watch(page, clear)
function search() {
  clear()
  applied.value = query.value.trim()
  page.value = 1
}
// 상태 칸: 처리할 것만 색 딱지로 두고, 정상·완료는 글자로, 끝난 것은 흐린 글자로 낮춘다.
const PLAIN = ['active','approved','actioned']
const QUIET = ['upheld','reversed','dismissed','rejected','excluded','withdrawn','deleted','ended','paused','draft','not_started']
function mark(field,value) {
  if (!['status','review_status','delivery_status'].includes(field)) return ''
  const state = String(value ?? '').toLowerCase()
  if (tone(state) === 'warn') return ['tag','warn']
  if (field === 'delivery_status' && state === 'active') return 'tag'
  return PLAIN.includes(state) ? '' : QUIET.includes(state) ? 'quiet' : 'tag'
}
function display(field,value) {
  if (field.endsWith('_at')) return when(value)
  if (['status','review_status','delivery_status','role','action','reason_code','target_type'].includes(field)) return named(value)
  if (NUMBERS.includes(field) && typeof value === 'number') return value.toLocaleString('ko-KR')
  return value ?? '—'
}
let revision = 0
async function open(row) {
  const current = ++revision
  detailError.value = ''
  selected.value = null
  loading.value=true
  await nextTick()
  detail.value?.focus({preventScroll:true})
  if (window.innerWidth<=1050) detail.value?.scrollIntoView({block:'start'})
  try {
    const item = props.inline ? row : await api('admin/' + props.path + '/' + encodeURIComponent(row[props.keyField]))
    if (current === revision) selected.value = item
  } catch (err) {
    if (current === revision) detailError.value = err.message
  } finally { if (current === revision) loading.value=false }
}
async function changed(message) {
  notify(message)
  clear()
  await nextTick()
  await reload()
}
</script>
<template>
  <section class="stack">
    <slot name="summary" :data="shown" />
    <form class="tools" @submit.prevent="search">
      <input v-if="placeholder" v-model="query" :placeholder="placeholder" :aria-label="placeholder" maxlength="80" type="search">
      <select v-if="statuses" v-model="status" :aria-label="title+' 필터'" @change="search">
        <option value="">전체</option>
        <option v-for="key in statuses" :key="key" :value="key">{{ named(key) }}</option>
      </select>
      <button v-if="placeholder" class="primary with-icon" type="submit"><ConsoleIcon name="search" />검색</button>
      <button type="button" class="with-icon" @click="reload"><ConsoleIcon name="refresh" />새로고침</button>
    </form>
    <RequestStatus v-if="error" :error="error" @retry="reload" />
    <div v-else :class="{split:opened}">
    <div v-if="!shown" class="panel waiting" role="status" aria-label="목록을 불러오는 중"><i v-for="n in 6" :key="n"></i></div>
    <div v-else class="panel list" :aria-busy="busy" :class="{busy}">
      <div v-if="!shown.items.length" class="empty"><b>조건에 맞는 결과가 없습니다</b>
        <small v-if="status || applied">{{ applied ? '검색어나 필터를' : '필터를' }} 바꿔 다시 확인해 보세요.</small></div>
      <div v-else class="scroll" tabindex="0" role="region" :aria-label="title+' 표'"><table>
        <thead><tr><th v-for="(name,field) in visible" :key="field" :class="{number:NUMBERS.includes(field)}">{{ name }}</th><th class="act">상세</th></tr></thead>
        <tbody><tr v-for="row in shown.items" :key="row.id" :class="{picked:row.id===selected?.id}">
          <td v-for="(name,field) in visible" :key="field" :data-title="name" :class="{number:NUMBERS.includes(field)}">
            <slot :name="'cell-'+field" :row="row">
              <span :class="mark(field,row[field])">{{ display(field,row[field]) }}</span>
            </slot>
          </td>
          <td class="act"><button :aria-label="title+' '+row.id+' 상세'" :aria-expanded="row.id===selected?.id" class="with-icon" @click="open(row)">보기<ConsoleIcon name="next" :size="14" /></button></td>
        </tr></tbody>
      </table></div>
      <ListPager v-if="shown.total" v-model="page" class="foot" :total="shown.total" :size="SIZE" :disabled="busy" />
    </div>
    <article v-if="opened" ref="detail" class="panel stack side" tabindex="-1" aria-labelledby="detail-title">
      <div class="line"><h2 id="detail-title">{{ title }} 상세</h2>
        <button class="icon-only" aria-label="상세 닫기" title="닫기" @click="clear"><ConsoleIcon name="close" /></button></div>
      <p v-if="detailError" role="alert">{{ detailError }}</p>
      <slot v-else-if="selected" :key="selected.id" :item="selected" :changed="changed" :reload="reload" />
      <p v-else class="muted" role="status">상세 정보 확인 중…</p>
    </article>
    </div>
  </section>
</template>
<style scoped>
td {max-width:320px;overflow:hidden;text-overflow:ellipsis}
.picked > td {background:#f0f5ff}
.list {padding:0;overflow:hidden}
.list table {transition:opacity .15s ease-out}
.list.busy table {opacity:.5}
.list :is(th,td) {padding-inline:10px}
.list :is(th,td):first-child {padding-left:20px}
.list :is(th,td).act {padding-right:20px}
.foot {padding:14px 20px 16px;border-top:1px solid #ebeff5}
.quiet {color:var(--muted)}
.act button {gap:2px;padding:4px 4px 4px 8px;border-color:transparent;background:none;color:var(--accent)}
.act button:hover {background:#edf3ff}
.empty {display:grid;gap:4px;justify-items:center;padding:56px 20px}
.waiting {display:grid;gap:14px}
.waiting i {height:34px;border-radius:8px;background:#eef1f5;animation:waiting 1.4s ease-in-out infinite alternate}
@keyframes waiting {to {opacity:.5}}
@media(prefers-reduced-motion:reduce) {.waiting i {animation:none}.list table {transition:none}}
.side {overflow-wrap:anywhere}
@media(min-width:1051px){.side{position:sticky;top:85px;max-height:calc(100dvh - 101px);overflow:auto}}
@media(max-width:1050px){.side:focus-within{scroll-margin-top:16px}}
input {flex:1;min-width:150px}
@media (max-width:660px) {
  form input {flex-basis:100%}
  thead {position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
  .list {padding:14px}
  .foot {padding:14px 0 0}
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

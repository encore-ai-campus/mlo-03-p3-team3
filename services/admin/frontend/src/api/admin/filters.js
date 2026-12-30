import { reactive,computed,ref } from 'vue'
const hour = 3600000
const kst = t => new Date(t+9*hour).toISOString().slice(0,10)
export const filters = reactive({hours:24, compare:'previous', unit:'hour',
  start:kst(Date.now()), end:kst(Date.now()), now:Date.now(),auto:true})
export function range(f) {
  const end = f.hours ? f.now : Date.parse(f.end+'T00:00:00+09:00')+24*hour
  const start = f.hours ? end-f.hours*hour : Date.parse(f.start+'T00:00:00+09:00')
  if (!(end>start && end-start<=31*24*hour)) return ''
  return new URLSearchParams({from:new Date(start).toISOString(), to:new Date(end).toISOString(),
    compare:f.compare,granularity:f.unit}).toString()
}
export const query = computed(()=>range(filters))
// 검색 집계는 매시 정각에 시작하는 한 시간 단위다. 직접 지정한 날짜는 그대로 둔다.
export const searchQuery = computed(() => range({...filters, now: Math.floor(filters.now / hour) * hour}))
export const refreshVersion = ref(0)
export function refresh() {
  filters.now = Date.now()
  refreshVersion.value++
}
export function selectPeriod(n) {
  filters.hours=n
  filters.unit=n>24 || !n?'day':'hour'
  refresh()
}

import { reactive,computed,ref,watch } from 'vue'
const hour = 3600000
const kst = t => new Date(t+9*hour).toISOString().slice(0,10)
// 고른 기간은 이 탭에 적어 두어 새로고침해도 24시간으로 돌아가지 않게 한다.
const store = typeof sessionStorage === 'undefined' ? null : sessionStorage
function remembered() {
  try {
    const {hours,start,end} = JSON.parse(store?.getItem('admin-period') || '{}')
    const day = /^\d{4}-\d{2}-\d{2}$/
    if (![1,24,168,720,0].includes(hours)) return {}
    return hours ? {hours} : day.test(start) && day.test(end) ? {hours,start,end} : {}
  } catch { return {} }
}
export const filters = reactive({hours:24,
  start:kst(Date.now()), end:kst(Date.now()), now:Date.now(), ...remembered()})
watch(() => [filters.hours,filters.start,filters.end], ([hours,start,end]) => {
  try { store?.setItem('admin-period', JSON.stringify({hours,start,end})) } catch { /* 저장하지 못해도 조회는 그대로 된다. */ }
})
// 막대 단위는 조회 기간이 정한다. 1시간은 분, 24시간은 시간, 그보다 길면 하루 단위다.
const unit = hours => ({1:'minute',24:'hour'})[hours] ?? 'day'
export function range(f) {
  const end = f.hours ? f.now : Date.parse(f.end+'T00:00:00+09:00')+24*hour
  const start = f.hours ? end-f.hours*hour : Date.parse(f.start+'T00:00:00+09:00')
  if (!(end>start && end-start<=31*24*hour)) return ''
  return new URLSearchParams({from:new Date(start).toISOString(), to:new Date(end).toISOString(),
    compare:'previous',granularity:f.unit}).toString()
}
export const query = computed(()=>range({...filters, unit:unit(filters.hours)}))
export const periodKey = () => [filters.hours,filters.start,filters.end].join()
// 검색 집계는 매시 정각에 시작하는 한 시간 단위다. 직접 지정한 날짜는 그대로 둔다.
export const searchQuery = computed(() => range({...filters, unit: filters.hours === 1 ? 'hour' : unit(filters.hours), now: Math.floor(filters.now / hour) * hour}))
export const refreshVersion = ref(0)
export function refresh() {
  filters.now = Date.now()
  refreshVersion.value++
}
export function selectPeriod(n) {
  filters.hours=n
  refresh()
}

// 광고 상태 문구와 대시보드 계산. 화면에서 떼어 두어 테스트한다.
export const STATES = {
  preparing: { label: '준비 중', tone: 'wait' },
  in_review: { label: '검토 중', tone: 'wait' },
  rejected: { label: '승인되지 않음', tone: 'no' },
  ready: { label: '시작 전', tone: 'wait' },
  active: { label: '진행 중', tone: 'on' },
  paused: { label: '멈춤', tone: 'wait' },
  ended: { label: '끝남', tone: 'end' },
}

const END = ['end', '끝내기']
const ACTIONS = {
  ready: [['start', '광고 시작'], END],
  active: [['pause', '잠시 멈추기'], END],
  paused: [['resume', '다시 시작'], END],
  ended: [],
}
export const actionsFor = state => ACTIONS[state] ?? [END]

export function changeText(now, before) {
  if (!before) return ''
  const percent = Math.round((now - before) / before * 100)
  if (!percent) return '이전 기간과 같아요'
  return `이전 기간보다 ${Math.abs(percent).toLocaleString('ko-KR')}% ${percent > 0 ? '늘었어요' : '줄었어요'}`
}

// 눈금 위쪽 값. 87이면 100, 230이면 500처럼 읽기 쉬운 수로 올린다.
function roundUp(value) {
  if (value <= 5) return 5
  const unit = 10 ** Math.floor(Math.log10(value))
  return [1, 2, 5, 10].map(step => step * unit).find(step => step >= value)
}

export function chart(daily) {
  const top = roundUp(Math.max(0, ...daily.map(day => day.served)))
  const last = Math.max(1, daily.length - 1)
  const points = daily.map((day, index) => ({
    ...day, x: index / last * 100, y: 100 - day.served / top * 100,
  }))
  return { points, top }
}

export function daysLeft(end, now = new Date()) {
  return Math.max(0, Math.ceil((new Date(end) - now) / 86400000))
}

// 날짜만 있는 값(2026-12-28)은 UTC로 읽혀 하루 어긋날 수 있어 직접 나눈다.
export function dayText(value) {
  const [, month, day] = value.split('-')
  return `${Number(month)}월 ${Number(day)}일`
}
export const dateText = value => new Date(value).toLocaleDateString('ko-KR', { month: 'long', day: 'numeric' })

export function snsUrl(host = location.hostname, configured = import.meta.env.VITE_SNS_URL) {
  return configured || 'https://' + host.replace(/^ads\./, 'www.')
}

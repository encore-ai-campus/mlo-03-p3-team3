// 심사 상태에서 고를 수 있는 결정. 서버의 REVIEW_STEPS와 같다.
const APPROVE = ['approved', '승인']
const REJECT = ['rejected', '반려']
const STEPS = {
  pending: [APPROVE, REJECT],
  approved: [['suspended', '노출 중단']],
  suspended: [APPROVE, REJECT],
}
export const decisions = status => STEPS[status] ?? []

export const REVIEW = { draft: '작성 중', pending: '대기', approved: '승인', rejected: '반려', suspended: '노출 중단' }
// 캠페인의 심사 상태는 응답에서 대문자, 필터에서 소문자다.
export const CAMPAIGN = {
  ...REVIEW, DRAFT: '작성 중', PENDING: '대기', APPROVED: '승인', REJECTED: '반려',
  NOT_STARTED: '시작 전', ACTIVE: '진행 중', PAUSED: '멈춤', SUSPENDED: '강제 중단', EXHAUSTED: '예산 소진', ENDED: '끝남',
}
export const MONEY = { VIRTUAL_CREDIT: '크레딧 지급', CLICK_CHARGE: '클릭 과금', CLICK_REVERSAL: '과금 취소' }
export const won = value => value == null ? '—' : value.toLocaleString('ko-KR') + '원'
export const targetText = targets => targets.length
  ? targets.map(row => row.type === 'tag' ? '#' + row.name : row.name ?? row.type).join(', ') + '에 관심 있는 회원' : '모든 회원'

const PAUSE = ['pause', '잠시 멈춤']
const RESUME = ['resume', '다시 시작']
const END = ['end', '끝내기']
// 강제 중단은 광고주가 다시 켤 수 없다.
export const stopSteps = item => item.delivery_status === 'ENDED' ? []
  : [item.suspended_at ? ['restore', '중단 해제'] : ['suspend', '강제 중단']]
export const campaignSteps = status => ({ draft: [END], active: [PAUSE, END], paused: [RESUME, END] })[status] ?? []

// 성과 행의 이름. 옛 응답이나 지워진 대상은 번호만 있다.
export const rowName = (unit, row) => row.id == null ? '미연결' : row.name || unit + ' #' + row.id
// 자료가 생기기 전의 날은 빠진 날로 세지 않는다.
export const missingDays = data => (data?.missing_days ?? []).filter(day => !data.since || day >= data.since)
// 4번째부터 유효 노출률이 30% 넘게 떨어진 소재. 옛 응답에는 하락률만 있다.
export const isTired = row => row.fatigue?.review ?? row.fatigue_drop > 30
// 막대가 빗금인 까닭. 다음 날까지 누를 수 있고 7일을 기다린 뒤 아침에 집계하므로 마지막 날에서 9일 뒤에 확정된다.
export function pendingText(rows, missing) {
  const waiting = rows.filter(row => row.provisional)
  if (!waiting.length) return ''
  const head = waiting.length === rows.filter(row => row.value != null).length ? '모두 집계 중' : '빗금은 집계 중'
  if (missing) return head + ', 빠진 날이 채워진 뒤 확정'
  const day = new Date(Date.parse(waiting.at(-1).label) + 9 * DAY)
  return `${head}, ${day.getUTCMonth() + 1}월 ${day.getUTCDate()}일쯤 확정`
}
// 소재 교체 칸의 글자. 값이 없으면 문제없음이 아니라 판단 전이다.
export const tiredText = row => isTired(row) ? '바꿀 때' : row.fatigue_drop == null ? '판단 전' : '이상 없음'
export const AD_UNITS = { advertiser: '광고주', campaign: '캠페인', group: '그룹', creative: '소재' }
export const childLevel = level => Object.keys(AD_UNITS)[Object.keys(AD_UNITS).indexOf(level) + 1] ?? null
// 이름이나 번호로 찾고 정렬한다. 모르는 값은 0으로 보지 않고 늘 맨 뒤에 둔다.
export function sortRows(rows, unit, word, { key, down }) {
  const text = word.replace(/^#/, '').toLowerCase()
  const value = row => key === 'name' ? rowName(unit, row) : row[key]
  return rows.filter(row => !text || rowName(unit, row).toLowerCase().includes(text) || String(row.id) === text).sort((a, b) => {
    const [left, right] = [value(a), value(b)]
    if (left == null || right == null) return (left == null) - (right == null)
    return (key === 'name' ? left.localeCompare(right, 'ko') : left - right) * (down ? -1 : 1)
  })
}
// 집계가 늦은 것과 끝난 것을 글자로 나눈다. days는 최근 날짜부터다.
export function freshness(job) {
  const done = job.days.filter(day => day.status === 'success').length
  const text = `${job.days.length}일 중 ${done}일 완료`
  const latest = job.days[0]
  if (latest.status === 'success') return { label: '최신', tone: 'ok', text: `${latest.partition_dt}까지 집계 · ${text}` }
  const last = job.days.find(day => day.status === 'success')
  const label = { failed: '집계 실패', running: '집계 중' }[latest.status] ?? '수집 늦음'
  return { label, tone: 'warn', text: (last ? last.partition_dt + '까지 집계' : '이 기간에 집계된 날 없음') + ' · ' + text }
}
export function settleText(data) {
  if (data.total?.final) return '전환 확정'
  return '전환 집계 중' + (data.final_until ? ' · ' + data.final_until + '에 내보낸 광고까지 확정' : '')
}

const DAY = 86400000
// 성과는 하루가 끝난 뒤 확정한다. 한국 시간 어제까지 days일을 고른다.
// withToday면 낮에 3시간마다 넣는 오늘의 잠정값도 더 본다. 아직 없으면 서버가 어제까지만 센다.
export function reportRange(days, now = Date.now(), withToday = false) {
  const today = Math.floor((now + 9 * 3600000) / DAY) * DAY - 9 * 3600000
  return { from: new Date(today - days * DAY).toISOString(), to: new Date(withToday ? today + DAY : today).toISOString() }
}

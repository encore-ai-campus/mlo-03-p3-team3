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
export const missingDays = data => (data.missing_days ?? []).filter(day => !data.since || day >= data.since)
// 4번째부터 유효 노출률이 30% 넘게 떨어진 소재. 옛 응답에는 하락률만 있다.
export const isTired = row => row.fatigue?.review ?? row.fatigue_drop > 30
// 유효 클릭에서 빠진 까닭. 모르는 값은 적지 않는다.
export const invalidText = row => [
  ['무효 클릭', row.invalid, '건'], ['반복', row.repeated, '건'], ['같은 노출 중복', row.duplicated, '건'],
  ['과금 취소', row.reversed, '건'], ['검토 후보', row.review_count, '명'],
].filter(([, count]) => count != null).map(([title, count, unit]) => `${title} ${count.toLocaleString('ko-KR')}${unit}`).join(' · ')
export function settleText(data) {
  if (data.total?.final) return '전환 확정'
  return '전환 집계 중' + (data.final_until ? ' · ' + data.final_until + ' 송출분까지 확정' : '')
}

const DAY = 86400000
// 성과는 하루가 끝난 뒤 집계한다. 한국 시간 어제까지 days일을 고른다.
export function reportRange(days, now = Date.now()) {
  const today = Math.floor((now + 9 * 3600000) / DAY) * DAY - 9 * 3600000
  return { from: new Date(today - days * DAY).toISOString(), to: new Date(today).toISOString() }
}

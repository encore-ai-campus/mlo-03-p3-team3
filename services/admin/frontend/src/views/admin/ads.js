// 심사 상태에서 고를 수 있는 결정. 서버의 REVIEW_STEPS와 같다.
const APPROVE = ['approved', '승인']
const REJECT = ['rejected', '반려']
const STEPS = {
  pending: [APPROVE, REJECT],
  approved: [['suspended', '노출 중단']],
  suspended: [APPROVE, REJECT],
}
export const decisions = status => STEPS[status] ?? []

export const REVIEW = { pending: '대기', approved: '승인', rejected: '반려', suspended: '노출 중단' }
export const CAMPAIGN = { draft: '시작 전', active: '진행 중', paused: '멈춤', ended: '끝남' }

const PAUSE = ['pause', '잠시 멈춤']
const RESUME = ['resume', '다시 시작']
const END = ['end', '끝내기']
export const campaignSteps = status => ({ draft: [END], active: [PAUSE, END], paused: [RESUME, END] })[status] ?? []

const DAY = 86400000
// 성과는 하루가 끝난 뒤 집계한다. 한국 시간 어제까지 days일을 고른다.
export function reportRange(days, now = Date.now()) {
  const today = Math.floor((now + 9 * 3600000) / DAY) * DAY - 9 * 3600000
  return { from: new Date(today - days * DAY).toISOString(), to: new Date(today).toISOString() }
}

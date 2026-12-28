// 심사 상태에서 고를 수 있는 결정. 서버의 REVIEW_STEPS와 같다.
const APPROVE = ['approved', '승인']
const REJECT = ['rejected', '반려']
const STEPS = {
  pending: [APPROVE, REJECT],
  approved: [['suspended', '노출 중단']],
  suspended: [APPROVE, REJECT],
}
export const decisions = status => STEPS[status] ?? []

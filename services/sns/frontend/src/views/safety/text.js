// 설정의 내 조치·신고 내역에 보여 줄 문장. 서버 코드값을 당사자가 바로 이해할 수 있는 말로 바꾼다.
export const TARGETS = { post: '게시물', comment: '댓글', user: '계정' }

export const formatDate = value => new Date(value).toLocaleString('ko-KR', { month: 'long', day: 'numeric', hour: 'numeric', minute: '2-digit' })

export const formatDay = value => new Date(value).toLocaleDateString('ko-KR', { month: 'long', day: 'numeric' })

const TITLES = {
  warn: target => target === 'user' ? '계정에 경고를 받았어요' : `내 ${TARGETS[target]}에 경고를 받았어요`,
  hide: target => `내 ${TARGETS[target]}이 숨겨졌어요`,
  suspend: () => '계정 이용이 정지됐어요',
  restore: target => `내 ${TARGETS[target]}이 다시 공개됐어요`,
  unsuspend: () => '계정 이용 정지가 풀렸어요',
}
export const actionTitle = action => TITLES[action.action_type]?.(action.target_type) || '운영팀이 조치했어요'

const APPEALS = {
  received: ['이의제기 접수됨', '검토가 끝나면 결과를 여기에서 확인할 수 있어요.'],
  in_review: ['이의제기 검토 중', '검토가 끝나면 결과를 여기에서 확인할 수 있어요.'],
  upheld: ['원래 조치 유지', '다시 검토했지만 조치를 유지하기로 했어요.'],
  reversed: ['조치 취소됨', '이의제기를 받아들여 조치를 취소했어요.'],
}
export function appealView(status) {
  const [label, text] = APPEALS[status] || ['이의제기 처리 중', '']
  return { label, text, open: !['upheld', 'reversed'].includes(status) }
}

// 조치를 받은 날부터 이의제기 결과까지의 순서. 이의제기 전에는 보여 줄 단계가 없다.
// appeal(이의제기 목록의 항목)을 불러오지 못했으면 날짜와 결정 사유만 빠진다.
export function actionSteps(action, appeal) {
  if (!action.appeal_status) return []
  const { label, text, open } = appealView(action.appeal_status)
  return [
    { label: '조치를 받았어요', at: action.created_at, done: true },
    { label: '이의제기를 보냈어요', at: appeal?.created_at, done: true },
    { label, text, at: appeal?.decided_at, note: appeal?.decision_note, done: !open },
  ]
}

export const REPORT_STATUS = { received: '접수됨', pending: '검토 대기', in_review: '검토 중', actioned: '조치 완료', dismissed: '조치 없음' }

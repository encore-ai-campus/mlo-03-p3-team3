const metrics = {
  users: ['전체 회원', '명', '탈퇴 제외', 'users'],
  joined: ['오늘 가입', '명', '오늘 0시부터', 'users'],
  posts: ['오늘 게시글', '건', '오늘 0시부터', 'posts'],
  pending: ['미처리 신고', '건', '검토 중 포함', 'reports'],
}

export function cards(values) {
  return Object.entries(metrics).filter(([key]) => key in values).map(([key, [name, unit, caption, icon]]) =>
    ({ key, name, unit, caption, icon, value: values[key].toLocaleString('ko-KR') }))
}

const date = new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', month:'2-digit', day:'2-digit',
  hour:'2-digit', minute:'2-digit', hourCycle:'h23' })
export const when = value => value ? date.format(new Date(value)) : '—'

const labels = {
  role:'역할 변경', policy:'탐지 정책',
  critical:'긴급', high:'높음', medium:'검토', low:'참고', scan:'규칙 실행',
  appeal:'이의제기', upheld:'유지', reversed:'취소',
  sexual:'성적 콘텐츠',
  warn:'경고', spam:'도배·광고', abuse:'욕설·비방', hate:'혐오 표현', privacy:'개인정보', etc:'기타',
  received:'접수', pending:'대기', in_review:'검토 중', dismissed:'기각', actioned:'조치 완료',
  active:'정상', suspended:'정지', withdrawn:'탈퇴', deleted:'삭제', hidden:'숨김', open:'접수',
  post:'게시글', user:'회원', incident:'사건', comment:'댓글', hide:'숨김', restore:'복원',
  suspend:'정지', unsuspend:'정지 해제', dismiss:'기각', review:'검토 시작', reveal:'원문 열람',
  approved:'승인', held:'보류', rejected:'반려', excluded:'제외', 'creator.review':'보상 후보 심사',
  admin:'관리자', member:'일반', operator:'운영자', analyst:'분석가', ad_manager:'광고관리자',
}
export const label = value => labels[value] ?? value
export const tone = value => ['received','pending','open','suspended','hidden','exhausted'].includes(value?.toLowerCase())
  ? 'warn' : ['active','actioned','approved'].includes(value?.toLowerCase()) ? 'ok' : ''

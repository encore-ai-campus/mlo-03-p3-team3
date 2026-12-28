// 설정 목록. 실제로 동작하는 항목만 넣는다. words는 검색에만 쓰는 비슷한 말이다.
export const GROUPS = [
  ['내 계정', [
    { id: 'password', label: '비밀번호 변경', icon: 'lock', words: '암호 보안 로그인' },
    { id: 'devices', label: '로그인한 기기', icon: 'device', words: '보안 브라우저 로그아웃' },
  ]],
  ['tmi 사용 방식', [
    { id: 'profile', label: '프로필 편집', icon: 'user', words: '사진 이름 닉네임 소개' },
    { id: 'notifications', label: '알림', icon: 'bell', words: '댓글 언급 좋아요 팔로워 초대' },
  ]],
  ['내 콘텐츠를 볼 수 있는 사람', [
    { id: 'blocked', label: '차단한 계정', icon: 'block', words: '차단 해제' },
  ]],
  ['안전', [
    { id: 'actions', label: '내 조치', icon: 'safety', words: '이의제기 경고 정지 안전 센터' },
    { id: 'reports', label: '신고 내역', icon: 'flag', words: '안전 센터 처리 상태' },
  ]],
  ['로그인', [
    { id: 'logout', label: '로그아웃', icon: 'logout', words: '' },
    { id: 'withdraw', label: '계정 탈퇴', icon: 'leave', words: '삭제 탈퇴' },
  ]],
]
const LABELS = Object.fromEntries(GROUPS.flatMap(([, items]) => items.map(item => [item.id, item.label])))

// 로그아웃은 화면이 아니라 바로 실행하는 버튼이다.
export const labelOf = id => id !== 'logout' && Object.hasOwn(LABELS, id) ? LABELS[id] : ''

export function findSettings(text) {
  const wanted = text.replace(/\s/g, '').toLowerCase()
  return GROUPS.map(([title, items]) => [title, items.filter(item =>
    (item.label + item.words).replace(/\s/g, '').toLowerCase().includes(wanted))])
    .filter(([, items]) => items.length)
}

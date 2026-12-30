export const groups = {
  현황:['overview'],
  '서비스 통계':['statistics','traffic','content','search','retention','creators'],
  '안전 관제':['posts','anomaly','reports','appeals'],
  '광고 운영':['adoverview','ads','campaigns','advertisers','newadvertiser','adbilling','adreports'],
  '운영 관리':['users','keywords','policies','audit'],
}

export const sections = {
  overview:['운영 개요','M2 12h5l3-8 4 16 3-8h5'],
  statistics:['회원 통계','M4 21v-3a6 6 0 0 1 12 0v3 M10 3a4 4 0 1 0 .01 0 M16 4q6 3 0 7m2 2q4 1 3 7'],
  traffic:['이용자 트래픽','M4 20V12h3v8z M11 20V4h3v16z M18 20v-9h3v9z','statistics'],
  content:['콘텐츠·상호작용','M3 4h18v16H3z M7 9h10M7 14h7','statistics'],
  search:['검색·트렌드','M3 18l6-7 4 4 8-9 M14 6h7v7','statistics'],
  retention:['전환·리텐션','M3 4h18l-7 9v6l-4 2v-8z','statistics'],
  // 계정 성장 분석(내부 이름 creators). 백엔드가 준비돼 /api/admin/access가 'creators'를 줄 때만 열린다.
  creators:['계정 성장 분석','M3 20h18M6 16l4-5 3 3 5-7M15 7h3v3'],
  posts:['콘텐츠 관제','M12 2l8 3v7q0 6-8 10-8-4-8-10V5z'],
  anomaly:['이상 행동 탐지','M12 3l10 18H2zM12 9v5m0 3v.2','reports'],
  reports:['신고·조치','M5 21V4q4-2 7 0t8 0v10q-4 2-8 0t-7 0'],
  appeals:['이의제기·탐지 품질','M10 4l-7 6 7 6M4 10h11q6 0 6 6v4','reports'],
  adoverview:['광고 현황','M3 12h4l3-7 4 14 3-7h4','reports'],
  ads:['소재 심사','M4 10v4l11 5V5zM7 15.5 8 20h3l-.8-3.2M19 10v4','reports'],
  advertisers:['광고주','M4 21V9h16v12zM3 9l2-5h14l2 5M10 21v-6h4v6','audit'],
  newadvertiser:['광고주 계정 만들기','M3 21v-3a6 6 0 0 1 12 0v3M9 3a4 4 0 1 0 .01 0M19 8v6M16 11h6','audit'],
  campaigns:['캠페인 관제','M4 5h16v14H4zM4 10h16M9 14h7','reports'],
  adbilling:['광고비','M3 7h18v12H3zM3 11h18M7 15h4','audit'],
  adreports:['광고 성과','M4 4v16h16M8 16v-4m4 4V8m4 8v-6','statistics'],
  users:['회원·계정 상태','M3 21v-3a6 6 0 0 1 12 0v3M9 3a4 4 0 1 0 .01 0M16 9l2 2 4-5'],
  keywords:['검색어 심사','M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0Zm-2 5 6 6M7 10l2 2 4-4','audit'],
  policies:['탐지 정책·경보','M3 6h6m4 0h8M9 4v4h4V4z M3 16h10m4 0h4M13 14v4h4v-4z','audit'],
  audit:['권한·감사 기록','M5 5h14v16H5zM9 3h6v4H9zM9 12h6m-6 4h4'],
}
// 서버가 관리자에게만 여는 화면. 운영자는 감사 기록을 볼 수 있어 역할까지 확인한다.
const adminOnly = ['policies','advertisers','newadvertiser','adbilling']
export function permitted(page, allowed, role) {
  if (page === 'keywords' && !['operator','admin'].includes(role)) return false
  // 준비 신호가 있으면 Staff(관리자·운영자·분석가)가 읽는다. 심사는 화면에서 canReview로 한 번 더 나눈다.
  if (page === 'creators' && !['operator','admin','analyst'].includes(role)) return false
  return Object.hasOwn(sections,page) && (!adminOnly.includes(page) || role === 'admin') &&
    allowed.includes(sections[page][2] || page)
}
// 메뉴에서 숨기는 화면. 권한이 없으면 '권한 없음'으로도 보이지 않는다.
export const hiddenUnlessPermitted = ['keywords','creators']
// 개발 서버의 모의 자료(VITE_CREATOR_MOCK=1)는 백엔드 없이 화면을 보려는 것이라 준비 신호를 대신한다.
export const withDevSections = (allowed, mock) => mock && !allowed.includes('creators') ? [...allowed,'creators'] : allowed
export function sectionFor(hash, allowed, role) {
  const key = hash.slice(1).split('?')[0]
  return permitted(key,allowed,role) ? key : 'overview'
}

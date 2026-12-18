export const sections = {
  overview: ['대시보드', 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z'],
  users: ['회원 관리', 'M3 20v-2a5 5 0 0 1 5-5h3a5 5 0 0 1 5 5v2 M13 7a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0 M16 4a3.5 3.5 0 0 1 0 7 M18 14q4 1 3 6'],
  posts: ['게시글 관리', 'M5 3h10l4 4v14H5z M14 3v5h5 M9 12h6 M9 16h5'],
  reports: ['신고 관리', 'M5 21V4q4-2 7 0t8 0v10q-4 2-8 0t-7 0'],
  statistics: ['서비스 통계', 'M3 3v18h18 M8 16v-4 M13 16V6 M18 16V9'],
  audit: ['운영 기록', 'M3 12a9 9 0 1 0 2-6L3 8 M3 3v5h5 M12 7v5l3 2'],
}
export function sectionFor(hash, allowed) {
  const page = hash.slice(1)
  return Object.hasOwn(sections, page) && allowed.includes(page) ? page : 'overview'
}

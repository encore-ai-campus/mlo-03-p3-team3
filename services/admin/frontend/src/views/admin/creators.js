// 계정 성장 분석 화면의 계산. 주는 한국 시간 월요일 00:00~일요일 24:00, week_start는 그 주의 월요일이다.
const day = 86400000
const kst = 9 * 3600000

export function mondayOf(time) {
  const local = new Date(time + kst)
  const offset = (local.getUTCDay() + 6) % 7
  return new Date(Date.UTC(local.getUTCFullYear(), local.getUTCMonth(), local.getUTCDate() - offset)).toISOString().slice(0, 10)
}
export const addDays = (date, n) => new Date(Date.parse(date + 'T00:00:00Z') + n * day).toISOString().slice(0, 10)

// 월요일 M에 직전 주(M−7)를 잠정으로, 그 전 주를 확정으로 만든다(설계 4.1). 고를 수 있는 가장 최근 주는 M−7이다.
export function weekOptions(now, count = 12) {
  const latest = addDays(mondayOf(now), -7)
  return Array.from({ length: count }, (_, i) => addDays(latest, -7 * i))
}
// 마감 전 이번 주는 손으로 돌린 미리 보기가 게시됐을 때만 목록 맨 앞에 더한다(API의 preview_week).
export const withPreview = (weeks, preview) => preview && !weeks.includes(preview) ? [preview, ...weeks] : weeks
export const weekRange = week => week.slice(5).replace('-', '/') + ' ~ ' + addDays(week, 6).slice(5).replace('-', '/')

// 심사(POST)는 서버의 Operator(admin, operator)만. 분석가는 보기만 한다.
export const canReview = role => ['admin', 'operator'].includes(role)

export const sorts = [
  ['consistency', '꾸준함'],
  ['engagement_change', '반응률 변화'],
  ['follower_net', '팔로워 순증'],
]
export const percent = (rate, digits = 1) => rate == null ? null : Math.round(rate * 100 * 10 ** digits) / 10 ** digits
export function signed(value, unit = '') {
  if (value == null) return '—'
  return (value > 0 ? '+' : '') + value.toLocaleString('ko-KR') + unit
}
// engagement_change_ratio는 이번 주 ÷ 직전 4주. 1.25는 +25%다.
export const change = ratio => ratio == null ? '비교 불가' : signed(Math.round((ratio - 1) * 1000) / 10, '%')

// 설계 4.1의 품질 검사. 알 수 없는 번호는 그대로 보인다.
const checks = {
  'DQ-CR01': '계정·주 중복',
  'DQ-CR02': '활동 합계 불일치',
  'DQ-CR03': '작성자를 못 찾은 활동 1% 초과',
  'DQ-CR04': '팔로워 수와 사본 차이',
}
export const checkLabel = id => checks[id] ?? id
export const decisions = { approved: '승인', held: '보류' }
export const reviewLabels = { ...decisions, unreviewed: '미심사', stale: '심사 근거 변경' }
export const authorName = row => [row.author_nickname, row.author_handle && '@' + row.author_handle]
  .filter(Boolean).join(' · ') || '계정 ' + row.author_id

// 게시 상태와 활동 행을 같이 표시한다. 활동 행 결측은 차트의 빈 점으로 남긴다.
export function trend(weeks, publications) {
  const byWeek = new Map(weeks.map(row => [row.week_start, row]))
  return publications.map(publication => ({
    ...publication, ...byWeek.get(publication.week_start), missing: !byWeek.has(publication.week_start),
  }))
}
export const series = (rows, pick) => rows.map(row => ({
  label: row.week_start, value: row.missing ? null : pick(row), provisional: !row.missing && !row.is_final,
}))

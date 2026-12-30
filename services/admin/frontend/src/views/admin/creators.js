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
export const expectedFinal = (week, now) => addDays(week, 14) <= mondayOf(now)
export const weekRange = week => week.slice(5).replace('-', '/') + ' ~ ' + addDays(week, 6).slice(5).replace('-', '/')

// 심사(POST)는 서버의 Operator(admin, operator)만. 분석가는 보기만 한다.
export const canReview = role => ['admin', 'operator'].includes(role)

export const sorts = [
  ['consistency', '꾸준함'],
  ['engagement_change', '반응률 변화'],
  ['follower_net', '팔로워 순증'],
]
export const followerNet = row => row.lost_follower_count == null ? null : row.received_follow_count - row.lost_follower_count
export const percent = (rate, digits = 1) => rate == null ? null : Math.round(rate * 100 * 10 ** digits) / 10 ** digits
export function signed(value, unit = '') {
  if (value == null) return '—'
  return (value > 0 ? '+' : '') + value.toLocaleString('ko-KR') + unit
}
// engagement_change_ratio는 이번 주 ÷ 직전 4주. 1.25는 +25%다.
export const change = ratio => ratio == null ? '—' : signed(Math.round((ratio - 1) * 1000) / 10, '%')

export const flagged = row => (row.sanction_count || 0) > 0 || row.is_suspended || row.hidden_post_count > 0

// 설계 4.1의 품질 검사. 알 수 없는 번호는 그대로 보인다.
const checks = {
  'DQ-CR01': '계정·주 중복',
  'DQ-CR02': '활동 합계 불일치',
  'DQ-CR03': '작성자를 못 찾은 활동 1% 초과',
  'DQ-CR04': '팔로워 수와 사본 차이',
}
export const checkLabel = id => checks[id] ?? id
export const decisions = { approved: '승인', held: '보류' }

// 상세 추이: 고른 주까지 n주를 채운다. 활동이 없던 주는 행이 없어(CRG-D1) null로 둔다.
export function trend(weeks, until, count = 12) {
  const byWeek = new Map(weeks.map(row => [row.week_start, row]))
  return Array.from({ length: count }, (_, i) => {
    const week = addDays(until, -7 * (count - 1 - i))
    return byWeek.get(week) ?? { week_start: week, missing: true }
  })
}
export const series = (rows, pick) => rows.map(row => ({
  label: row.week_start, value: row.missing ? null : pick(row), provisional: !row.missing && !row.is_final,
}))

// 같은 주의 결정 목록에서 계정마다 마지막 결정을 고른다(추가만 하는 표).
export function latestDecisions(reviews) {
  const latest = new Map()
  for (const row of reviews || []) {
    const prev = latest.get(row.author_id)
    if (!prev || row.created_at > prev.created_at || (row.created_at === prev.created_at && row.id > prev.id)) latest.set(row.author_id, row)
  }
  return latest
}

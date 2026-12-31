// 광고 상태 문구와 대시보드 계산. 화면에서 떼어 두어 테스트한다.
export const STATES = {
  preparing: { label: '준비 중', tone: 'wait' },
  in_review: { label: '검토 중', tone: 'wait' },
  rejected: { label: '승인되지 않음', tone: 'no' },
  ready: { label: '시작 전', tone: 'wait' },
  active: { label: '진행 중', tone: 'on' },
  exhausted: { label: '예산 소진', tone: 'no' },
  paused: { label: '멈춤', tone: 'wait' },
  suspended: { label: '운영팀이 중단함', tone: 'no' },
  ended: { label: '끝남', tone: 'end' },
}

// 광고 유형. button은 피드 광고의 버튼 글자로, SNS의 views/feed/list.js와 같아야 한다.
export const AD_TYPES = [
  { id: 'site', label: '사이트·프로젝트', button: '자세히 보기' },
  { id: 'shop', label: '쇼핑', button: '구매하러 가기' },
  { id: 'recruit', label: '채용', button: '지원하기' },
  { id: 'event', label: '이벤트·예약', button: '신청하기' },
  { id: 'profile', label: '내 계정 알리기', button: '프로필 보기' },
]
export const buttonOf = id => AD_TYPES.find(type => type.id === id).button
export const adType = row => AD_TYPES.find(type => type.id === (row.landing_type === 'profile' ? 'profile' : row.link_type)) ?? AD_TYPES[0]

export const creativeForm = row => ({
  type: row ? adType(row).id : 'site', headline: row?.headline ?? '', body: row?.body ?? '',
  landing_url: row?.landing_url ?? '', media_id: row?.media_id ?? null, image_url: row?.image_url ?? '',
})
// 화면에서 고른 유형을 서버가 받는 모양으로 바꾼다. 내 계정이면 주소를 보내지 않는다.
export function creativeOf({ type, headline, body, landing_url, media_id }) {
  const landing = type === 'profile' ? { landing_type: 'profile' } : { landing_type: 'url', landing_url, link_type: type }
  return { headline, body, media_id, ...landing }
}

const DAY = 86400000
const END = ['end', '끝내기']
const ACTIONS = {
  ready: [['pause', '잠시 멈추기'], END],
  active: [['pause', '잠시 멈추기'], END],
  exhausted: [['pause', '잠시 멈추기'], END],
  paused: [['resume', '다시 시작'], END],
  ended: [],
}
export const actionsFor = state => ACTIONS[state] ?? [END]

export function periodText(item) {
  // 승인 전에는 날짜가 바뀔 수 있어(게시물 홍보는 승인된 때부터 센다) 길이만 보여 준다.
  if (['preparing', 'in_review', 'rejected'].includes(item.state)) return `기간 ${Math.max(1, Math.round((new Date(item.ends_at) - new Date(item.starts_at)) / DAY))}일`
  const dates = `${dateText(item.starts_at)}부터 ${dateText(item.ends_at)}까지`
  return ['ended', 'ready'].includes(item.state) ? dates : `${dates}, ${daysLeft(item.ends_at)}일 남음`
}

// 고른 날짜와 서버 시각을 오간다. 끝나는 날은 그날 밤까지다.
export const dayStart = day => day + 'T00:00:00+09:00'
export const dayEnd = day => day + 'T23:59:59+09:00'
export const kstDay = value => new Date(new Date(value).getTime() + 9 * 3600000).toISOString().slice(0, 10)

export function changed(form, before) {
  return Object.fromEntries(Object.entries(form).filter(([key, value]) => JSON.stringify(value) !== JSON.stringify(before[key])))
}

export const canEdit = item => !['in_review', 'suspended', 'ended'].includes(item.state) && item.review_status !== 'PENDING'

export function needsSubmit(item, groups) {
  if (!canEdit(item)) return false
  if (item.review_status !== 'APPROVED') return true
  return groups.some(group => group.enabled && group.creatives.some(row => row.enabled && row.review_status === 'DRAFT'))
}

export function audienceText(targeting, names) {
  const likes = [...targeting.interest_ids.map(id => names[id] ?? id), ...(targeting.tags ?? []).map(tag => '#' + tag)]
  return likes.length ? likes.join(', ') + '에 관심 있는 회원' : '모든 회원'
}

// 적은 글을 태그로 나눠 더한다. SNS처럼 대소문자만 다르면 같은 태그다.
export function addTags(tags, text, max) {
  const next = [...tags]
  for (const tag of text.split(/[\s,#]+/)) {
    if (tag && next.length < max && !next.some(old => old.toLowerCase() === tag.toLowerCase())) next.push(tag)
  }
  return next
}

// 그룹 화면에서 고른 대상을 서버가 받는 모양으로 바꾼다.
export function targetingOf({ audience, interest_ids, tags }) {
  if (audience === 'interest' && !interest_ids.length) throw new Error('관심사를 하나 이상 골라 주세요.')
  if (audience === 'tag' && !tags.length) throw new Error('태그를 하나 이상 적어 주세요.')
  return { interest_ids: audience === 'interest' ? interest_ids : [], tags: audience === 'tag' ? tags : [], placements: ['FEED'] }
}

export const countText = value => value == null ? '-' : value.toLocaleString('ko-KR')
export const wonText = value => value == null ? '-' : Math.round(value).toLocaleString('ko-KR') + '원'

// 화면에서 본 횟수 대비 클릭. 본 횟수가 없으면 0%가 아니라 알 수 없음이다.
export function clickRate(results) {
  if (!results?.viewable) return '-'
  return (results.clicks / results.viewable * 100).toLocaleString('ko-KR', { maximumFractionDigits: 2 }) + '%'
}

// 한국 시간 오늘까지 days일. 화면의 끝나는 날은 그날을 포함한다.
export function lastDays(days, now = Date.now()) {
  const day = ago => new Date(now + 9 * 3600000 - ago * DAY).toISOString().slice(0, 10)
  return { from: day(days - 1), until: day(0) }
}
export const nextDay = value => new Date(Date.parse(value) + DAY).toISOString().slice(0, 10)

export function changeText(now, before) {
  if (!before) return ''
  const percent = Math.round((now - before) / before * 100)
  if (!percent) return '이전 기간과 같아요'
  return `이전 기간보다 ${Math.abs(percent).toLocaleString('ko-KR')}% ${percent > 0 ? '늘었어요' : '줄었어요'}`
}

// 눈금 위쪽 값. 87이면 100, 230이면 500처럼 읽기 쉬운 수로 올린다.
function roundUp(value) {
  if (value <= 5) return 5
  const unit = 10 ** Math.floor(Math.log10(value))
  return [1, 2, 5, 10].map(step => step * unit).find(step => step >= value)
}

export function chart(daily) {
  const top = roundUp(Math.max(0, ...daily.map(day => day.served)))
  const last = Math.max(1, daily.length - 1)
  const points = daily.map((day, index) => ({
    ...day, x: index / last * 100, y: 100 - day.served / top * 100,
  }))
  return { points, top }
}

export function daysLeft(end, now = new Date()) {
  return Math.max(0, Math.ceil((new Date(end) - now) / DAY))
}

// 날짜만 있는 값(2026-12-28)은 UTC로 읽혀 하루 어긋날 수 있어 직접 나눈다.
export function dayText(value) {
  const [, month, day] = value.split('-')
  return `${Number(month)}월 ${Number(day)}일`
}
export const dateText = value => new Date(value).toLocaleDateString('ko-KR', { timeZone: 'Asia/Seoul', month: 'long', day: 'numeric' })

export function snsUrl(host = location.hostname, configured = import.meta.env.VITE_SNS_URL) {
  return configured || 'https://' + host.replace(/^ads\./, 'www.')
}

// 소재별 전환 비교. 새 필드(name, follows, final_until 등)가 없는 옛 응답에서도 읽는다.
export const creativeName = row => row.name || '소재 #' + row.creative_id
export const AUDIENCES = { virtual: '가상 회원(시뮬레이션)', real: '실제 회원' }
// 처음에는 클릭이 가장 많은 소재와 팔로우가 가장 많은 소재를 놓는다. 이미 고른 소재가 남아 있으면 그대로 둔다.
export function pickPair(items, before = []) {
  const kept = before.filter(id => items.some(row => row.creative_id === id))
  const most = key => [...items].sort((a, b) => (b[key] ?? 0) - (a[key] ?? 0))
  const order = [most('clicks')[0], ...most(items.some(row => row.follows != null) ? 'follows' : 'conversions'), ...items]
  return [...new Set([...kept, ...order.filter(Boolean).map(row => row.creative_id)])].slice(0, 2)
}
// 우연으로 보기 어려울 만큼 차이가 날 때만 더 많은 쪽을 고른다(두 건수의 차이가 표준오차의 1.96배 이상).
const ENOUGH = 10
export function clearWinner(a, b, key) {
  if (a[key] == null || b[key] == null) return null
  const sum = a[key] + b[key]
  return sum >= ENOUGH && Math.abs(a[key] - b[key]) >= 1.96 * Math.sqrt(sum) ? (a[key] > b[key] ? a : b) : null
}
// 두 소재를 견준 한 문장. early는 아직 판단하기 이르다는 뜻이다.
export function judge(a, b) {
  if (!a || !b || a.follows == null || b.follows == null) return null
  const sum = a.follows + b.follows
  if (sum < ENOUGH) return { early: true, text: `팔로우가 모두 ${sum}건이라 어느 소재가 나은지 말하기엔 일러요.` }
  const follows = clearWinner(a, b, 'follows')
  if (!follows) return { early: true, text: '팔로우 차이가 크지 않아 어느 소재가 낫다고 말하기 어려워요.' }
  const clicks = clearWinner(a, b, 'clicks')
  const name = `'${creativeName(follows)}'`
  if (!clicks) return { text: `${name} 소재에서 팔로우가 더 많이 나왔어요. 클릭은 비슷해요.` }
  return { text: clicks === follows ? `${name} 소재가 클릭도 팔로우도 더 많아요.` : `${name} 소재가 클릭은 적지만 팔로우는 더 많아요.` }
}

const addDays = (day, count) => new Date(Date.parse(day) + count * DAY).toISOString().slice(0, 10)
// 자료가 생기기 전의 날은 빠진 날로 세지 않는다.
export const missingDays = analysis => (analysis?.missing_days ?? []).filter(day => !analysis.since || day >= analysis.since)
// 날짜별 막대의 하루하루. 집계가 끝난 날에 항목이 없으면 실제 0이고, 집계되지 않은 날은 null이다.
export function dayRows(result, first, last) {
  const found = Object.fromEntries(result.items.map(item => [item.date, item]))
  const rows = []
  for (let date = result.since > first ? result.since : first; date <= last; date = nextDay(date)) {
    const gap = result.missing_days.includes(date)
    rows.push({ date, clicks: gap ? null : found[date]?.clicks ?? 0, spend: gap ? null : found[date] ? found[date].spend : 0 })
  }
  return rows
}
// 다음 날까지 누를 수 있고 7일을 기다린 뒤 아침에 집계하므로, 마지막 날에서 9일 뒤에 확정된다.
export function settleText(analysis, last) {
  if (!analysis.items?.length || analysis.items.every(row => row.final)) return ''
  const done = analysis.final_until ? `${dayText(analysis.final_until)}에 나간 광고까지 확정됐어요. ` : ''
  return done + (missingDays(analysis).length ? '빠진 날의 자료가 채워져야 나머지도 확정돼요.' : `이 기간은 ${dayText(addDays(last, 9))}쯤 확정돼요.`)
}

// 고칠 수 없는 이유. 고칠 수 있으면 비어 있다.
export function lockedText(item) {
  if (canEdit(item)) return ''
  if (item.state === 'ended') return '끝난 광고라 고칠 수 없어요.'
  return item.state === 'suspended' ? '운영팀이 중단한 광고라 고칠 수 없어요.' : '심사 중이라 지금은 고칠 수 없어요.'
}

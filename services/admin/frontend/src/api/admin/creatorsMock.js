// 개발 서버 전용 모의 응답. VITE_CREATOR_MOCK=1로 vite 개발 서버를 띄울 때만 creators.js가 불러온다.
// 빌드에는 들어가지 않는다(vite.config.js의 __CREATOR_MOCK__이 빌드에서 false). 값은 시연용 가짜다.
import { addDays, followerNet, weekOptions } from '../../views/admin/creators'

const WEEKS = 20
const names = ['하늘', '바다', '솔', '도담', '나래', '라온', '마루', '보람', '새봄', '아름', '여울', '이든', '조은', '찬솔', '푸름', '한결',
  '가람', '누리', '다온', '로운', '미르', '별', '시온', '온새', '윤슬', '재이', '지음', '초롱', '토리', '해나', '해솔', '휘']

function random(seed) {
  let s = seed >>> 0
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0
    return s / 2 ** 32
  }
}

function build(now) {
  const weeks = weekOptions(now, WEEKS).reverse()
  const rows = []
  names.forEach((name, i) => {
    const r = random(i + 7)
    const author_id = 1000 + i * 37
    const steady = r()
    const growth = r() * 0.06 - 0.02
    let followers = Math.round(20 + r() * 400)
    const history = []
    weeks.forEach((week, w) => {
      if (w < (i % 5) * 2) return
      const posts = r() < 0.35 + steady * 0.6 ? 1 + Math.floor(r() * 5) : 0
      const exposure = Math.round((posts ? 120 : 30) + r() * 900 * (1 + steady))
      const rate = exposure < 100 ? null : Math.max(0.005, 0.02 + steady * 0.05 + growth * w * 0.1 + (r() - 0.5) * 0.02)
      const reactions = rate == null ? Math.floor(r() * 4) : Math.round(exposure * rate)
      const likes = Math.round(reactions * 0.7)
      const comments = reactions - likes - (reactions > 3 ? 1 : 0)
      const gained = Math.round(r() * 12 * (1 + steady))
      const lost = Math.round(r() * 6)
      const known = w >= 4
      followers = Math.max(0, followers + gained - lost)
      if (!posts && reactions === 0 && gained === 0 && lost === 0) return
      history.push({ week, posts, rate })
      const recent = history.slice(-8)
      const prev4 = history.slice(-5, -1).filter(h => h.rate != null)
      const base = prev4.length ? prev4.reduce((s, h) => s + h.rate, 0) / prev4.length : null
      let streak = 0
      for (let k = history.length - 1; k > 0 && history[k].rate != null && history[k - 1].rate != null && history[k].rate > history[k - 1].rate; k--) streak++
      const hidden = r() < 0.08 ? 1 : 0
      rows.push({
        week_start: week, author_id, author_handle: 'creator' + author_id, author_nickname: name,
        post_count: posts, hidden_post_count: hidden,
        received_exposure_count: exposure, received_view_count: Math.round(exposure * (0.2 + r() * 0.2)),
        viewer_count: Math.round(exposure * 0.45),
        received_like_count: likes, received_bookmark_count: reactions > 3 ? 1 : 0, received_comment_count: Math.max(0, comments),
        received_follow_count: gained, lost_follower_count: known ? lost : null, follower_count: known ? followers : null,
        // 서버가 DECIMAL을 문자열로 줄 때도 화면이 맞게 보이는지 보려고 문자열로 둔다.
        engagement_rate: rate == null ? null : rate.toFixed(4),
        engagement_change_ratio: rate == null || !base ? null : (rate / base).toFixed(4),
        engagement_up_streak_weeks: streak,
        active_week_count_8w: recent.filter(h => h.posts > 0).length,
        history_week_count: Math.min(8, history.length),
        sanction_count: hidden && r() < 0.6 ? 1 : 0, is_suspended: i === 13,
        is_virtual: i % 4 === 3, is_final: false, computed_at: '',
      })
    })
  })
  const latest = weeks.at(-1)
  for (const row of rows) {
    row.is_final = row.week_start !== latest
    row.computed_at = addDays(row.week_start, row.is_final ? 14 : 7) + 'T21:30:00Z'
  }
  return { rows, latest, oldest: weeks[0] }
}

const order = {
  consistency: (a, b) => b.active_week_count_8w - a.active_week_count_8w || b.engagement_up_streak_weeks - a.engagement_up_streak_weeks,
  engagement_change: (a, b) => (b.engagement_change_ratio ?? -1) - (a.engagement_change_ratio ?? -1),
  follower_net: (a, b) => (followerNet(b) ?? -1e9) - (followerNet(a) ?? -1e9),
}

let store
let reviews
export function resetMock(now = Date.now()) {
  store = build(now)
  const week = addDays(store.latest, -7)
  reviews = [
    { id: 1, week_start: week, author_id: 1000, decision: 'held', note: '숨긴 글 확인 후 다시 봄', reviewer_id: 2, idempotency_key: 'seed-1', created_at: addDays(week, 15) + 'T01:00:00Z' },
    { id: 2, week_start: week, author_id: 1000, decision: 'approved', note: '확인 완료', reviewer_id: 2, idempotency_key: 'seed-2', created_at: addDays(week, 15) + 'T03:00:00Z' },
    { id: 3, week_start: week, author_id: 1074, decision: 'held', note: '반응 급증 원인 확인 필요', reviewer_id: 3, idempotency_key: 'seed-3', created_at: addDays(week, 15) + 'T04:00:00Z' },
  ]
}

const fail = (status, message) => Object.assign(new Error(message), { status })
const wait = signal => new Promise((resolve, reject) => {
  const timer = setTimeout(resolve, import.meta.env.MODE === 'test' ? 0 : 250)
  signal?.addEventListener('abort', () => { clearTimeout(timer); reject(fail(0, 'aborted')) })
})

export async function mockApi(path, { method = 'GET', body, key, signal } = {}) {
  if (!store) resetMock()
  await wait(signal)
  const url = new URL('/api/' + path, 'http://mock')
  const q = url.searchParams
  const parts = url.pathname.split('/').slice(4)
  if (parts[0] === 'reviews' && method === 'GET') {
    return { items: reviews.filter(row => row.week_start === q.get('week')).map(row => ({ ...row })) }
  }
  if (parts.length === 2 && parts[1] === 'reviews' && method === 'POST') {
    if (!key || key.length > 36) throw fail(422, 'Idempotency-Key가 필요합니다.')
    const done = reviews.find(row => row.idempotency_key === key)
    if (done) return { ...done }
    if (!['approved', 'held'].includes(body?.decision) || (body.note || '').length > 500) throw fail(422, '입력 내용을 확인해 주세요.')
    const row = { id: reviews.length + 1, week_start: body.week_start, author_id: Number(parts[0]), decision: body.decision,
      note: body.note || null, reviewer_id: 2, idempotency_key: key, created_at: new Date().toISOString() }
    reviews.push(row)
    globalThis.window?.dispatchEvent(new Event('admin-changed'))
    return { ...row }
  }
  if (parts.length === 1 && method === 'GET') {
    const id = Number(parts[0])
    const weeks = store.rows.filter(row => row.author_id === id)
    if (!weeks.length) throw fail(404, '계정을 찾을 수 없습니다.')
    const count = Math.min(52, Number(q.get('weeks')) || 12)
    const first = addDays(store.latest, -7 * (count - 1))
    const last = weeks.at(-1)
    return { author_id: id, author_handle: last.author_handle, author_nickname: last.author_nickname, metric_version: 'crg-v1',
      weeks: weeks.filter(row => row.week_start >= first).map(row => ({ ...row })) }
  }
  if (!parts.length && method === 'GET') {
    const week = q.get('week')
    // 가장 오래된 주는 미집계, 최근 잠정 주는 품질 경고가 있는 상태를 보여 준다.
    const all = week === store.oldest ? [] : store.rows.filter(row => row.week_start === week)
    const min = Number(q.get('min_active_weeks')) || 0
    const hide = q.get('hide_sanctioned') === 'true'
    const kept = all.filter(row => row.active_week_count_8w >= min && !(hide && (row.sanction_count > 0 || row.is_suspended)))
      .sort((a, b) => order[q.get('sort')]?.(a, b) || a.author_id - b.author_id)
    const offset = Number(q.get('cursor')) || 0
    const limit = Math.min(100, Number(q.get('limit')) || 20)
    const items = kept.slice(offset, offset + limit).map(row => ({ ...row }))
    return {
      week_start: week, is_final: week !== store.latest, metric_version: all.length ? 'crg-v1' : null,
      computed_at: all[0]?.computed_at ?? null,
      quality_warning: week === store.latest ? { checks: [{ check_id: 'DQ-CR03', severity: 'warning' }] } : null,
      summary: { author_count: all.length, candidate_count: kept.length },
      items, next_cursor: offset + limit < kept.length ? String(offset + limit) : null,
    }
  }
  throw fail(404, '요청을 처리하지 못했습니다.')
}

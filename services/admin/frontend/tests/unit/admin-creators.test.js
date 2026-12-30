import { createSSRApp, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useResource as resource } from '../../src/api/admin/resource'
import CreatorsPage from '../../src/views/admin/pages/creators.vue'
import CreatorDetail from '../../src/components/admin/CreatorDetail.vue'
import CreatorReview from '../../src/components/admin/CreatorReview.vue'
import { detailPath, listPath, mocked, normalizeWeek, reviewCreator, resetReviewKeys, reviewKey, reviewsPath, submitReview } from '../../src/api/admin/creators'
import { mockApi, resetMock } from '../../src/api/admin/creatorsMock'
import {
  canReview, change, expectedFinal, followerNet, latestDecisions, mondayOf, trend, weekOptions,
} from '../../src/views/admin/creators'

const now = Date.parse('2026-12-30T03:00:00Z')

vi.mock('../../src/api/admin/resource', () => ({ useResource: vi.fn() }))

afterEach(() => vi.unstubAllGlobals())

describe('주 계산(KST 월요일)', () => {
  it('KST 기준 월요일과 고를 수 있는 주를 만든다', () => {
    expect(mondayOf(now)).toBe('2026-12-28')
    // 일요일 23시 KST는 아직 그 주다.
    expect(mondayOf(Date.parse('2027-01-03T14:59:00Z'))).toBe('2026-12-28')
    expect(mondayOf(Date.parse('2027-01-03T15:00:00Z'))).toBe('2027-01-04')
    const weeks = weekOptions(now)
    expect(weeks).toHaveLength(12)
    expect(weeks[0]).toBe('2026-12-21')
    expect(expectedFinal('2026-12-21', now)).toBe(false)
    expect(expectedFinal('2026-12-14', now)).toBe(true)
  })
})

describe('API 계약', () => {
  it('설계 5장의 경로와 쿼리를 만든다', () => {
    expect(listPath({ week: '' })).toBe('')
    const path = listPath({ week: '2026-12-21', sort: 'follower_net', minActiveWeeks: 6, hideSanctioned: true, cursor: 'abc' })
    const [route, query] = path.split('?')
    expect(route).toBe('admin/creators')
    expect(Object.fromEntries(new URLSearchParams(query))).toEqual({
      week: '2026-12-21', sort: 'follower_net', limit: '20', min_active_weeks: '6', hide_sanctioned: 'true', cursor: 'abc',
    })
    expect(detailPath(1000)).toBe('admin/creators/1000?weeks=12')
    expect(reviewsPath('2026-12-21')).toBe('admin/creators/reviews?week=2026-12-21')
  })

  it('승인·보류는 Idempotency-Key와 creator_reviews 열 이름으로 보낸다', async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ id: 1 }))
    vi.stubGlobal('fetch', fetch)
    vi.stubGlobal('window', { dispatchEvent: vi.fn() })
    const key = '00000000-0000-4000-8000-000000000000'
    await reviewCreator(1000, { week_start: '2026-12-14', decision: 'held', note: '확인 필요' }, key)
    const [url, options] = fetch.mock.calls[0]
    expect(url).toBe('/api/admin/creators/1000/reviews')
    expect(options.method).toBe('POST')
    expect(options.headers['Idempotency-Key']).toBe(key)
    expect(JSON.parse(options.body)).toEqual({ week_start: '2026-12-14', decision: 'held', note: '확인 필요' })
  })

  it('시험에서는 모의 자료가 꺼져 실제 요청 경로를 쓴다', () => {
    expect(mocked).toBe(false)
  })

  it('결과를 모르는 실패(504) 뒤에는 같은 내용이면 같은 키를, 내용이 바뀌면 새 키를 쓴다', async () => {
    vi.stubGlobal('window', { dispatchEvent: vi.fn() })
    const fetch = vi.fn()
      .mockResolvedValueOnce(Response.json({ detail: 'Gateway Timeout' }, { status: 504 }))
      .mockResolvedValueOnce(Response.json({ id: 9 }))
      .mockResolvedValueOnce(Response.json({ id: 10 }))
    vi.stubGlobal('fetch', fetch)
    const body = { week_start: '2026-12-14', decision: 'approved', note: '확인' }
    await expect(submitReview(2000, body)).rejects.toMatchObject({ status: 504 })
    const first = fetch.mock.calls[0][1].headers['Idempotency-Key']
    // 창을 닫았다 다시 열어 같은 결정을 보내는 경우: 컴포넌트가 아니라 모듈이 키를 들고 있다.
    expect(reviewKey(2000, { ...body })).toBe(first)
    expect(reviewKey(2000, { ...body, note: '다른 메모' })).not.toBe(first)
    expect(reviewKey(2000, { ...body, decision: 'held' })).not.toBe(first)
    expect(reviewKey(2001, body)).not.toBe(first)
    await submitReview(2000, { ...body })
    expect(fetch.mock.calls[1][1].headers['Idempotency-Key']).toBe(first)
    // 성공을 확인한 뒤의 새 제출은 새 키다.
    await submitReview(2000, { ...body })
    expect(fetch.mock.calls[2][1].headers['Idempotency-Key']).not.toBe(first)
  })

  // 응답 순서를 시험이 정하도록 fetch를 하나씩 붙잡아 둔다.
  function heldFetch() {
    const calls = []
    const fetch = vi.fn((url, options) => new Promise(resolve => calls.push({ key: options.headers['Idempotency-Key'], resolve })))
    vi.stubGlobal('fetch', fetch)
    vi.stubGlobal('window', { dispatchEvent: vi.fn() })
    return calls
  }
  const ok = () => Response.json({ id: 1 })
  const timeout = () => Response.json({ detail: 'Gateway Timeout' }, { status: 504 })
  const flush = () => new Promise(resolve => setTimeout(resolve, 0))

  it('로그아웃·새 로그인 뒤에는 이전 운영자의 키를 쓰지 않고, 이전 세션의 늦은 응답은 새 키를 지우지 않는다', async () => {
    resetReviewKeys()
    const calls = heldFetch()
    const body = { week_start: '2026-12-14', decision: 'approved', note: '세션' }
    // 운영자 A: 저장 뒤 504
    const a = submitReview(3000, body)
    await flush()
    calls[0].resolve(timeout())
    await expect(a).rejects.toMatchObject({ status: 504 })
    const keyA = calls[0].key
    // A의 같은 내용 재시도가 아직 진행 중일 때 로그아웃하고 운영자 B가 로그인한다.
    const lateA = submitReview(3000, body)
    await flush()
    expect(calls[1].key).toBe(keyA)
    resetReviewKeys()
    const b = submitReview(3000, body)
    await flush()
    expect(calls[2].key).not.toBe(keyA)
    const keyB = calls[2].key
    calls[1].resolve(ok())
    await lateA
    calls[2].resolve(timeout())
    await expect(b).rejects.toMatchObject({ status: 504 })
    // 늦은 A 성공이 B의 키를 지우지 않았으므로 B의 재시도는 같은 키다.
    expect(reviewKey(3000, body)).toBe(keyB)
  })

  it('같은 키의 늦은 성공 응답은 그 뒤 제출의 키를 지우지 않는다', async () => {
    resetReviewKeys()
    const calls = heldFetch()
    const body = { week_start: '2026-12-14', decision: 'held', note: '경합' }
    // 화면 재진입으로 같은 키 A 요청이 둘 진행된다.
    const a1 = submitReview(3001, body)
    const a2 = submitReview(3001, body)
    await flush()
    expect(calls[0].key).toBe(calls[1].key)
    const keyA = calls[0].key
    calls[0].resolve(ok())
    await a1
    // 새 제출 B는 새 키를 받는다.
    const b = submitReview(3001, body)
    await flush()
    const keyB = calls[2].key
    expect(keyB).not.toBe(keyA)
    calls[1].resolve(ok())
    await a2
    calls[2].resolve(timeout())
    await expect(b).rejects.toMatchObject({ status: 504 })
    const retry = submitReview(3001, body)
    await flush()
    expect(calls[3].key).toBe(keyB)
    calls[3].resolve(ok())
    await retry
  })

  it('문자열 DECIMAL을 숫자로 바꾸고 NULL은 그대로 둔다', () => {
    expect(normalizeWeek({ engagement_rate: '0.0412', engagement_change_ratio: null })).toEqual({ engagement_rate: 0.0412, engagement_change_ratio: null })
  })
})

describe('지표 표시', () => {
  it('팔로워 순증, 4주 변화, 역할, 마지막 결정을 계산한다', () => {
    expect(followerNet({ received_follow_count: 5, lost_follower_count: 8 })).toBe(-3)
    expect(followerNet({ received_follow_count: 5, lost_follower_count: null })).toBeNull()
    expect(change(1.25)).toBe('+25%')
    expect(change(null)).toBe('—')
    expect(canReview('operator')).toBe(true)
    expect(canReview('admin')).toBe(true)
    expect(canReview('analyst')).toBe(false)
    const latest = latestDecisions([
      { id: 1, author_id: 7, decision: 'held', created_at: '2026-12-29T01:00:00Z' },
      { id: 2, author_id: 7, decision: 'approved', created_at: '2026-12-29T02:00:00Z' },
    ])
    expect(latest.get(7).decision).toBe('approved')
  })

  it('활동이 없던 주는 빈칸으로 채워 12주를 만든다', () => {
    const rows = trend([{ week_start: '2026-12-14', post_count: 2 }], '2026-12-21')
    expect(rows).toHaveLength(12)
    expect(rows.at(-1)).toEqual({ week_start: '2026-12-21', missing: true })
    expect(rows.at(-2).post_count).toBe(2)
  })
})

describe('개발용 모의 자료', () => {
  beforeEach(() => resetMock(now))

  it('필터·정렬·커서와 잠정 주, 품질 경고, 미집계 주를 돌려준다', async () => {
    const all = await mockApi(listPath({ week: '2026-12-21', limit: 100 }))
    expect(all.is_final).toBe(false)
    expect(all.quality_warning.checks[0].check_id).toBe('DQ-CR03')
    expect(all.summary.author_count).toBe(all.items.length)
    // 가상 회원은 거르지 않는다.
    expect(all.items.some(row => row.is_virtual)).toBe(true)
    const strict = await mockApi(listPath({ week: '2026-12-21', minActiveWeeks: 6, hideSanctioned: true, sort: 'follower_net', limit: 5 }))
    expect(strict.items.every(row => row.active_week_count_8w >= 6 && !row.sanction_count && !row.is_suspended)).toBe(true)
    const nets = strict.items.map(followerNet)
    expect(nets).toEqual([...nets].sort((a, b) => b - a))
    if (strict.next_cursor) {
      const next = await mockApi(listPath({ week: '2026-12-21', minActiveWeeks: 6, hideSanctioned: true, sort: 'follower_net', limit: 5, cursor: strict.next_cursor }))
      expect(next.items[0].author_id).not.toBe(strict.items[0].author_id)
    }
    const final = await mockApi(listPath({ week: '2026-12-14' }))
    expect(final.is_final).toBe(true)
    const missing = await mockApi(listPath({ week: weekOptions(now, 20).at(-1) }))
    expect(missing.computed_at).toBeNull()
  })

  it('같은 Idempotency-Key는 한 번만 기록한다', async () => {
    const body = { week_start: '2026-12-14', decision: 'approved', note: '' }
    const first = await mockApi('admin/creators/1037/reviews', { method: 'POST', body, key: 'k-1' })
    const again = await mockApi('admin/creators/1037/reviews', { method: 'POST', body, key: 'k-1' })
    expect(again.id).toBe(first.id)
    const list = await mockApi(reviewsPath('2026-12-14'))
    expect(list.items.filter(row => row.author_id === 1037)).toHaveLength(1)
    await expect(mockApi('admin/creators/1037/reviews', { method: 'POST', body })).rejects.toMatchObject({ status: 422 })
  })
})

describe('화면', () => {
  const row = {
    week_start: '2026-12-21', author_id: 1000, author_handle: 'creator1000', author_nickname: '하늘', post_count: 3, hidden_post_count: 1,
    received_exposure_count: 900, received_view_count: 200, viewer_count: 400, received_like_count: 30, received_bookmark_count: 1,
    received_comment_count: 5, received_follow_count: 9, lost_follower_count: 2, follower_count: 120, engagement_rate: 0.04,
    engagement_change_ratio: 1.2, engagement_up_streak_weeks: 3, active_week_count_8w: 7, history_week_count: 8, sanction_count: 1,
    is_suspended: false, is_virtual: true, is_final: false, computed_at: '2026-12-28T21:30:00Z',
  }
  const list = { week_start: '2026-12-21', is_final: false, metric_version: 'crg-v1', computed_at: row.computed_at,
    quality_warning: { checks: [{ check_id: 'DQ-CR03', severity: 'warning' }] }, summary: { author_count: 40, candidate_count: 12 },
    items: [row], next_cursor: 'n1' }
  const responses = {}
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(now)
    vi.stubGlobal('window', { addEventListener: vi.fn(), removeEventListener: vi.fn() })
    vi.stubGlobal('history', { replaceState: vi.fn() })
    resource.mockImplementation(path => ({ data: ref(responses[path()?.split('?')[0]] ?? null), error: ref(''), busy: ref(false), reload: vi.fn() }))
  })
  afterEach(() => vi.useRealTimers())
  async function render(component, props, role = 'analyst') {
    const app = createSSRApp(component, props)
    app.provide('consoleRole', ref(role))
    return renderToString(app)
  }

  it('목록에 잠정 배지, 품질 경고, 후보 수, 가상·제재 표시와 정렬 3종을 보인다', async () => {
    vi.stubGlobal('location', { hash: '#creators?week=2026-12-21' })
    Object.assign(responses, { 'admin/creators': list, 'admin/creators/reviews': { items: [] } })
    const html = await render(CreatorsPage)
    for (const word of ['잠정 주', 'DQ-CR03', '데이터 품질 경고', '12', '가상', '제재 1', '숨김 1', '꾸준함순', '반응률 변화순', '팔로워 순증순',
      '+7', '+20%', '미심사', 'aria-label="하늘 · @creator1000 상세"', '보상은 자동으로 지급되지 않습니다']) {
      expect(html).toContain(word)
    }
    expect(html).not.toContain('개발용 모의 자료')
  })

  it('미집계 주와 빈 목록을 구별한다', async () => {
    vi.stubGlobal('location', { hash: '#creators?week=2026-12-14' })
    Object.assign(responses, { 'admin/creators': { ...list, is_final: true, computed_at: null, quality_warning: null, items: [] } })
    expect(await render(CreatorsPage)).toContain('아직 집계되지 않았습니다')
    Object.assign(responses, { 'admin/creators': { ...list, is_final: true, quality_warning: null, items: [] } })
    const html = await render(CreatorsPage)
    expect(html).toContain('조건에 맞는 계정이 없습니다')
    expect(html).toContain('확정 주')
  })

  it('상세는 분석가에게 보기만, 운영자에게 승인·보류를 보인다', async () => {
    Object.assign(responses, { 'admin/creators/1000': { author_id: 1000, author_handle: 'creator1000', author_nickname: '하늘', metric_version: 'crg-v1',
      weeks: [{ ...row, week_start: '2026-12-14', is_final: true }, row] } })
    const props = { authorId: 1000, week: '2026-12-21', reviews: [{ id: 5, author_id: 1000, week_start: '2026-12-21', decision: 'held', note: '확인', reviewer_id: 2, created_at: '2026-12-29T01:00:00Z' }] }
    const analyst = await render(CreatorDetail, props)
    for (const word of ['쓴 글 추이', '받은 노출 추이', '반응률 추이', '팔로워 수 추이', '기록 없음', '가상 회원', '보류 · 현재', '운영자와 관리자만']) {
      expect(analyst).toContain(word)
    }
    expect(analyst).not.toContain('승인 확정')
    const operator = await render(CreatorDetail, props, 'operator')
    expect(operator).toContain('심사 메모')
    expect(operator).toContain('잠정 주입니다')
    expect(operator).toContain('tabindex="-1"')
  })

  it('상세는 결정 기록 확인 중·실패·없음을 구별하고 확인 전에는 심사를 막는다', async () => {
    Object.assign(responses, { 'admin/creators/1000': { author_id: 1000, metric_version: 'crg-v1', weeks: [row] } })
    const base = { authorId: 1000, week: '2026-12-21', weekInfo: list }
    const failed = await render(CreatorDetail, { ...base, reviews: null, reviewsError: '서비스를 사용할 수 없습니다.' }, 'operator')
    expect(failed).toContain('결정 기록을 불러오지 못했습니다')
    expect(failed).toContain('다시 시도')
    expect(failed).not.toContain('아직 결정이 없습니다')
    expect(failed).toContain('결정 기록을 확인한 뒤 심사할 수 있습니다')
    expect(failed).toMatch(/<button[^>]*disabled[^>]*>승인<\/button>/)
    expect(failed).toContain('DQ-CR03')
    const loading = await render(CreatorDetail, { ...base, reviews: null, reviewsBusy: true }, 'operator')
    expect(loading).toContain('결정 기록 확인 중')
    expect(loading).not.toContain('아직 결정이 없습니다')
    const empty = await render(CreatorDetail, { ...base, reviews: [] }, 'operator')
    expect(empty).toContain('아직 결정이 없습니다')
    expect(empty).not.toMatch(/<button[^>]*disabled[^>]*>승인<\/button>/)
  })

  it('권한 안내는 역할로만 보이고, 이력 대기 안내는 심사 가능한 역할에서만 보인다', async () => {
    Object.assign(responses, { 'admin/creators/1000': { author_id: 1000, metric_version: 'crg-v1', weeks: [row] } })
    const restricted = '운영자와 관리자만'
    const waiting = '결정 기록을 확인한 뒤 심사할 수 있습니다'
    const loaded = { authorId: 1000, week: '2026-12-21', weekInfo: list, reviews: [] }
    for (const role of ['operator', 'admin']) {
      const html = await render(CreatorDetail, loaded, role)
      expect(html).toContain('심사 메모')
      expect(html).not.toContain(restricted)
      expect(html).not.toContain(waiting)
      const pending = await render(CreatorDetail, { ...loaded, reviews: null, reviewsBusy: true }, role)
      expect(pending).toContain(waiting)
      expect(pending).not.toContain(restricted)
    }
    for (const reviews of [[], null]) {
      const html = await render(CreatorDetail, { ...loaded, reviews }, 'analyst')
      expect(html).toContain(restricted)
      expect(html).not.toContain('심사 메모')
      expect(html).not.toContain(waiting)
    }
  })

  it('확인 창은 취소에 첫 초점을 두고 품질 경고를 함께 보인다', async () => {
    const html = await renderToString(createSSRApp(CreatorReview, { authorId: 1, name: '하늘', week: '2026-12-21', ready: true, warnings: ['DQ-CR03'] }))
    expect(html).toMatch(/<button[^>]*autofocus[^>]*>취소<\/button>/)
    expect(html).toContain('데이터 품질 경고: 작성자를 못 찾은 활동 1% 초과')
  })

  it('목록은 결정 기록 실패를 미심사로 보이지 않고 다시 시도를 준다', async () => {
    vi.stubGlobal('location', { hash: '#creators?week=2026-12-21' })
    resource.mockImplementation(path => {
      const route = path()?.split('?')[0]
      if (route === 'admin/creators/reviews') return { data: ref(null), error: ref('서비스를 사용할 수 없습니다.'), busy: ref(false), reload: vi.fn() }
      return { data: ref(route === 'admin/creators' ? list : null), error: ref(''), busy: ref(false), reload: vi.fn() }
    })
    const html = await render(CreatorsPage)
    expect(html).toContain('결정 기록을 불러오지 못했습니다')
    expect(html).toContain('확인 실패')
    expect(html).toContain('결정 기록 조회 실패')
    expect(html).not.toContain('미심사')
  })
})

import { afterEach, expect, it, vi } from 'vitest'
import { tracking } from '../../src/tracking'
import { searchHeaders, bindResults, trackResult } from '../../src/tracking/search'
import { appendNew } from '../../src/views/feed/list'
import { discovery } from '../../src/api/user'

vi.mock('../../src/tracking', () => ({ tracking: vi.fn() }))

afterEach(() => {
  vi.unstubAllGlobals()
  vi.resetAllMocks()
})

it('첫 검색과 이어 받기에서 방문 번호를 유지하고 후속 요청에만 이전 문맥을 붙인다', async () => {
  tracking.mockReturnValue({ visit: { id: () => 'visit' } })
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ items: [] }) })))
  await discovery.search('고양이', 'all', undefined, undefined, searchHeaders())
  await discovery.search('고양이', 'posts', 'after', 'popular', searchHeaders('proof'))
  expect(fetch.mock.calls[0][1].headers).toEqual({ 'X-Search-Visit': 'visit' })
  expect(fetch.mock.calls[1][1].headers).toEqual({ 'X-Search-Visit': 'visit', 'X-Search-Context': 'proof' })
  expect(fetch.mock.calls[1][0]).not.toContain('proof')
  await discovery.suggestPeople('민수', 20)
  expect(fetch.mock.calls[2][0]).toContain('scope=users&suggest=true&limit=20')
})

it('전체 검색은 유형별로 대응하는 토큰만 보내고 항목 정보는 보내지 않는다', () => {
  const push = vi.fn()
  tracking.mockReturnValue({ queue: { push } })
  const page = { scope: 'all', sections: { posts: [{ id: 7 }], users: [{ handle: 'oh' }], tags: [{ name: '가' }] },
    tracking: { context: 'ctx', posts: ['p'], users: ['u'], tags: ['t'] } }
  bindResults(page)
  for (const items of Object.values(page.sections)) trackResult(items[0])
  expect(push.mock.calls).toEqual(['p', 'u', 't'].map(result_token => ['search.result_clicked', { result_token }]))
})

it('추가 페이지를 합칠 때 중복 결과는 처음 받은 토큰을 유지한다', () => {
  const push = vi.fn()
  tracking.mockReturnValue({ queue: { push } })
  const first = { scope: 'posts', items: [{ id: 1 }], tracking: { posts: ['one'] } }
  const next = { scope: 'posts', items: [{ id: 1 }, { id: 2 }], tracking: { posts: ['duplicate', 'two'] } }
  bindResults(first)
  bindResults(next)
  appendNew(first.items, next.items).forEach(item => trackResult(item))
  expect(push.mock.calls.map(([, data]) => data.result_token)).toEqual(['one', 'two'])
})

it('방문 저장이나 수집이 실패해도 검색과 화면 이동이 가능하고 후속 조회를 새 검색으로 보내지 않는다', () => {
  tracking.mockImplementation(() => { throw new Error('storage') })
  expect(searchHeaders()).toEqual({})
  expect(searchHeaders(null)).toEqual({ 'X-Search-Context': '-' })
  expect(() => trackResult({ searchToken: 'signed' })).not.toThrow()
  const push = vi.fn()
  tracking.mockReturnValue({ queue: { push } })
  const page = { scope: 'users', items: [{ handle: 'oh' }], tracking: null }
  bindResults(page)
  trackResult(page.items[0])
  expect(push).not.toHaveBeenCalled()
})

it('프로필이나 태그로 이동할 때 현재 방문 기록에 검색 번호만 추가한다', () => {
  const replaceState = vi.fn()
  vi.stubGlobal('history', { state: { from: 'explore' }, replaceState })
  const push = vi.fn()
  tracking.mockReturnValue({ queue: { push } })
  trackResult({ handle: 'oh', searchToken: 'signed' }, 'search-id')
  expect(replaceState).toHaveBeenCalledWith({ from: 'explore', searchId: 'search-id' }, '')
  expect(push).toHaveBeenCalledOnce()
})

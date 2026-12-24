import { createSSRApp, effectScope } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { filters, refresh, selectPeriod } from '../../src/api/admin/filters'
import { useReport } from '../../src/api/admin/reports'
import ConsoleBar from '../../src/components/admin/ConsoleBar.vue'

describe('회원 통계 갱신', () => {
  const now = Date.parse('2026-12-22T01:00:00Z')
  const fetchMock = vi.fn()
  const requests = () => fetchMock.mock.calls.filter(([url]) => url.startsWith('/api/admin/members?'))
  const urls = () => requests().map(([url]) => url)
  const flush = () => vi.advanceTimersByTimeAsync(0)
  let scope

  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(now)
    vi.stubGlobal('fetch', fetchMock.mockReset().mockImplementation(async url =>
      url.startsWith('/api/admin/members?') ? Response.json({ total: requests().length * 10 }) : Response.json({})))
    Object.assign(filters, {
      hours: 0, start: '2026-12-18', end: '2026-12-20', compare: 'week_ago', unit: 'day', now, auto: true,
    })
    scope = effectScope()
  })

  afterEach(() => {
    scope.stop()
    vi.clearAllTimers()
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('직접 지정한 날짜와 비교·단위를 유지해 수동 갱신당 한 번 재조회한다', async () => {
    const members = scope.run(() => useReport('members', { refreshOnSameQuery: true }))
    await flush()
    const [initial] = urls()
    expect(Object.fromEntries(new URL(initial, 'http://localhost').searchParams)).toEqual({
      from: '2026-12-17T15:00:00.000Z', to: '2026-12-20T15:00:00.000Z',
      compare: 'week_ago', granularity: 'day',
    })
    expect(members.data.value.total).toBe(10)

    await vi.advanceTimersByTimeAsync(1_000)
    refresh()
    await flush()
    expect(urls()).toEqual([initial, initial])
    expect(members.data.value.total).toBe(20)
  })

  it('자동 갱신을 켜고 보이는 탭에서만 60초마다 같은 조건으로 한 번 재조회한다', async () => {
    const members = scope.run(() => useReport('members', { refreshOnSameQuery: true }))
    const tab = { hidden: false }
    vi.stubGlobal('document', tab)
    await renderToString(createSSRApp(ConsoleBar, { title: '회원 통계', stats: true, page: 'statistics' }))
    const [initial] = urls()

    await vi.advanceTimersByTimeAsync(59_999)
    expect(urls()).toEqual([initial])
    await vi.advanceTimersByTimeAsync(1)
    expect(urls()).toEqual([initial, initial])
    expect(members.data.value.total).toBe(20)

    filters.auto = false
    await vi.advanceTimersByTimeAsync(60_000)
    expect(urls()).toHaveLength(2)

    filters.auto = true
    tab.hidden = true
    await vi.advanceTimersByTimeAsync(60_000)
    expect(urls()).toHaveLength(2)

    tab.hidden = false
    await vi.advanceTimersByTimeAsync(60_000)
    expect(urls()).toEqual([initial, initial, initial])
    expect(members.data.value.total).toBe(30)
  })

  it('상대 기간에서 조회 주소와 갱신 신호가 함께 바뀌어도 한 번만 요청한다', async () => {
    const members = scope.run(() => useReport('members', { refreshOnSameQuery: true }))
    await flush()
    selectPeriod(24)
    await flush()
    expect(urls()).toHaveLength(2)

    await vi.advanceTimersByTimeAsync(60_000)
    refresh()
    await flush()
    expect(urls()).toHaveLength(3)
    expect(Object.fromEntries(new URL(urls().at(-1), 'http://localhost').searchParams)).toEqual({
      from: '2026-12-21T01:01:00.000Z', to: '2026-12-22T01:01:00.000Z',
      compare: 'week_ago', granularity: 'hour',
    })
    expect(members.data.value.total).toBe(30)
  })

  it('같은 조건의 이전 요청을 취소하고 늦은 응답을 무시한다', async () => {
    const members = scope.run(() => useReport('members', { refreshOnSameQuery: true }))
    await flush()
    const [initial] = urls()
    let resolveEarlier
    fetchMock.mockImplementationOnce(() => new Promise(resolve => { resolveEarlier = resolve }))
    refresh()
    await flush()
    expect(urls()).toEqual([initial, initial])
    const [, request] = requests()[1]

    refresh()
    await flush()
    expect(urls()).toEqual([initial, initial, initial])
    expect(request.signal.aborted).toBe(true)
    expect(members.data.value.total).toBe(30)

    resolveEarlier(Response.json({ total: 20 }))
    await flush()
    expect(members.data.value.total).toBe(30)
  })
})

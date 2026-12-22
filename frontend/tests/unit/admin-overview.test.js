import { createSSRApp, effectScope } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { filters, refresh, selectPeriod } from '../../src/api/admin/filters'
import { useReport } from '../../src/api/admin/reports'
import ConsoleBar from '../../src/components/admin/ConsoleBar.vue'
import { cards, when } from '../../src/views/admin/format'

it('0은 표시하고 권한 밖 지표는 생성하지 않는다', () => {
  const data = cards({pending: 0})
  expect(data).toHaveLength(1)
  expect(data[0].value).toBe('0')
  expect(when('2026-12-18T15:03:00Z')).toContain('19')
})

describe('운영 개요 갱신', () => {
  const now = Date.parse('2026-12-22T01:00:00Z')
  const fetchMock = vi.fn()
  const requests = route => fetchMock.mock.calls.filter(([url]) => url.startsWith('/api/admin/' + route + '?'))
  const dashboardUrls = () => requests('dashboard').map(([url]) => url)
  const flush = () => vi.advanceTimersByTimeAsync(0)
  let scope
  let dashboard

  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(now)
    vi.stubGlobal('fetch', fetchMock.mockReset().mockImplementation(async url =>
      url.startsWith('/api/admin/dashboard?')
        ? Response.json({ posts: { value: requests('dashboard').length * 10 } })
        : Response.json({})))
    Object.assign(filters, {
      hours: 0, start: '2026-12-18', end: '2026-12-20', compare: 'week_ago', unit: 'day', now, auto: true,
    })
    scope = effectScope()
    dashboard = scope.run(() => useReport('dashboard'))
  })

  afterEach(() => {
    scope.stop()
    vi.clearAllTimers()
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('직접 지정 조건을 유지해 한 번만 다시 요청하고 새 응답을 사용한다', async () => {
    await flush()
    const [initial] = dashboardUrls()
    expect(Object.fromEntries(new URL(initial, 'http://localhost').searchParams)).toEqual({
      from: '2026-12-17T15:00:00.000Z', to: '2026-12-20T15:00:00.000Z',
      compare: 'week_ago', granularity: 'day',
    })
    expect(dashboard.data.value.posts.value).toBe(10)

    await vi.advanceTimersByTimeAsync(1_000)
    refresh()
    await flush()
    expect(dashboardUrls()).toEqual([initial, initial])
    expect(dashboard.data.value.posts.value).toBe(20)
  })

  it('보이는 탭에서 자동 갱신을 켠 경우에만 60초마다 직접 지정 기간을 다시 조회한다', async () => {
    const tab = { hidden: false }
    vi.stubGlobal('document', tab)
    await renderToString(createSSRApp(ConsoleBar, { title: '운영 개요', stats: true, page: 'overview' }))
    const [initial] = dashboardUrls()

    await vi.advanceTimersByTimeAsync(59_999)
    expect(dashboardUrls()).toEqual([initial])
    await vi.advanceTimersByTimeAsync(1)
    expect(dashboardUrls()).toEqual([initial, initial])
    expect(dashboard.data.value.posts.value).toBe(20)

    filters.auto = false
    await vi.advanceTimersByTimeAsync(60_000)
    expect(dashboardUrls()).toHaveLength(2)

    filters.auto = true
    tab.hidden = true
    await vi.advanceTimersByTimeAsync(60_000)
    expect(dashboardUrls()).toHaveLength(2)

    tab.hidden = false
    await vi.advanceTimersByTimeAsync(60_000)
    expect(dashboardUrls()).toEqual([initial, initial, initial])
    expect(dashboard.data.value.posts.value).toBe(30)
  })

  it('직접 지정 기간 갱신은 개요만, 상대 기간 갱신은 이용자 트래픽도 한 번 다시 조회한다', async () => {
    scope.run(() => useReport('members'))
    refresh()
    await flush()
    expect(dashboardUrls()).toHaveLength(2)
    expect(requests('members')).toHaveLength(1)

    selectPeriod(24)
    await flush()
    expect(dashboardUrls()).toHaveLength(3)
    expect(requests('members')).toHaveLength(2)

    await vi.advanceTimersByTimeAsync(60_000)
    refresh()
    await flush()
    expect(dashboardUrls()).toHaveLength(4)
    expect(requests('members')).toHaveLength(3)
    const params = new URL(dashboardUrls().at(-1), 'http://localhost').searchParams
    expect(params.get('to')).toBe('2026-12-22T01:01:00.000Z')
    expect(params.get('from')).toBe('2026-12-21T01:01:00.000Z')
  })

  it('이전 응답이 늦게 도착해도 새 응답을 덮어쓰지 않는다', async () => {
    let resolveEarlier
    fetchMock.mockImplementationOnce(() => new Promise(resolve => { resolveEarlier = resolve }))
    refresh()
    await flush()
    expect(dashboardUrls()).toHaveLength(2)
    const [, request] = requests('dashboard')[1]

    refresh()
    await flush()
    expect(dashboardUrls()).toHaveLength(3)
    expect(request.signal.aborted).toBe(true)
    expect(dashboard.data.value.posts.value).toBe(30)

    resolveEarlier(Response.json({ posts: { value: 20 } }))
    await flush()
    expect(dashboard.data.value.posts.value).toBe(30)
  })
})

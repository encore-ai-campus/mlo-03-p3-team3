import { createSSRApp, effectScope } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { filters, query, refresh, selectPeriod } from '../../src/api/admin/filters'
import { useReport } from '../../src/api/admin/reports'
import ConsoleBar from '../../src/components/admin/ConsoleBar.vue'

let scope
let report
const requests = () => fetch.mock.calls.filter(([url]) => url.startsWith('/api/admin/keywords?')).map(([url]) => url)
const flush = () => vi.advanceTimersByTimeAsync(0)

beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(Date.parse('2026-12-29T17:40:00+09:00'))
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({items: []})))
  Object.assign(filters, { start: '2026-12-27', end: '2026-12-28', compare: 'previous', auto: true })
  selectPeriod(1)
  scope = effectScope()
  report = scope.run(() => useReport('keywords'))
})
afterEach(() => {
  scope.stop()
  vi.clearAllTimers()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

it('검색 화면과 CSV는 직전 완료 1시간을 쓰고 다른 화면은 현재 시각을 유지한다', async () => {
  const html = await renderToString(createSSRApp(ConsoleBar, { title: '검색', stats: true, page: 'search' }))
  const params = requests()[0].split('?')[1]
  expect(Object.fromEntries(new URLSearchParams(params))).toEqual({
    from: '2026-12-29T07:00:00.000Z', to: '2026-12-29T08:00:00.000Z', compare: 'previous', granularity: 'hour',
  })
  expect(html).toContain('직전 완료 1시간')
  expect(html).toContain('16:00')
  expect(html).toContain('17:00')
  expect(html.replaceAll('&amp;', '&')).toContain('/api/admin/stats/search/export?' + params)
  expect(new URLSearchParams(query.value).get('to')).toBe('2026-12-29T08:40:00.000Z')
})

it('같은 시간에도 새로고침하며 정각에 한 번만 다음 구간으로 넘어간다', async () => {
  const [initial] = requests()
  refresh()
  await flush()
  expect(requests()).toEqual([initial, initial])
  vi.setSystemTime(Date.parse('2026-12-29T18:00:00+09:00'))
  refresh()
  await flush()
  expect(requests()).toHaveLength(3)
  expect(new URL(requests()[2], 'http://localhost').searchParams.get('from')).toBe('2026-12-29T08:00:00.000Z')
})

it('같은 기간의 잠정값도 새로고침하면 확정된 클릭 수와 비율로 바뀐다', async () => {
  const [initial] = requests()
  for (const [quality_state, clicks, click_rate] of [['provisional', 3, 37.5], ['final', 5, 50]]) {
    const row = { word: '커피', quality_state, clicks, click_rate }
    fetch.mockResolvedValueOnce(Response.json({ items: [row], available: true }))
    refresh()
    await flush()
    expect(requests().at(-1)).toBe(initial)
    expect(report.data.value.items).toEqual([row])
  }
})

it('직접 지정한 한국 날짜와 비교 기준을 유지해 재조회하고 잘못된 기간은 요청하지 않는다', async () => {
  selectPeriod(0)
  filters.compare = 'day_ago'
  await flush()
  const url = requests()[1]
  expect(Object.fromEntries(new URL(url, 'http://localhost').searchParams)).toEqual({
    from: '2026-12-26T15:00:00.000Z', to: '2026-12-28T15:00:00.000Z', compare: 'day_ago', granularity: 'day',
  })
  refresh()
  await flush()
  expect(requests().slice(1)).toEqual([url, url])
  filters.start = '2026-12-30'
  refresh()
  await flush()
  expect(requests()).toHaveLength(3)
})

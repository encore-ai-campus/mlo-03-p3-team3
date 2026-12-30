import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { query, searchQuery, selectPeriod } from '../../src/api/admin/filters'
import LiveBadge from '../../src/components/admin/LiveBadge.vue'
import ConsoleBar from '../../src/components/admin/ConsoleBar.vue'

const unit = q => new URLSearchParams(q.value).get('granularity')
const bar = page => renderToString(createSSRApp(ConsoleBar, { title: '화면', stats: page !== 'campaigns', page }))

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({})))
})
afterEach(() => {
  vi.clearAllTimers()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

it('막대 단위는 조회 기간이 정한다', () => {
  for (const [hours, expected] of [[1, 'minute'], [24, 'hour'], [168, 'day'], [720, 'day'], [0, 'day']]) {
    selectPeriod(hours)
    expect(unit(query)).toBe(expected)
  }
})

it('시간 단위로만 집계하는 검색에는 분 단위를 보내지 않는다', () => {
  selectPeriod(1)
  expect(unit(searchQuery)).toBe('hour')
})

it('통계 화면은 집계 완료 시각만 보여 주고 비교·단위·새로고침은 두지 않는다', async () => {
  vi.setSystemTime(Date.parse('2026-12-30T10:14:00+09:00'))
  const html = await bar('overview')
  for (const word of ['비교', '새로고침', 'checkbox', '5분']) expect(html).not.toContain(word)
  expect(await renderToString(createSSRApp(LiveBadge, { since: Date.now() - 34000 }))).toContain('집계 완료 12. 30. 10:13 · 34초 전')
})

it('목록 화면에는 통계 집계 시각을 보여 주지 않는다', async () => {
  expect(await bar('campaigns')).not.toContain('집계')
})

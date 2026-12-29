import { createSSRApp, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it, vi } from 'vitest'
import { refreshVersion, searchQuery } from '../../src/api/admin/filters'
import { useResource } from '../../src/api/admin/resource'
import SearchFreshness from '../../src/components/admin/SearchFreshness.vue'

vi.mock('../../src/api/admin/resource', () => ({ useResource: vi.fn() }))

it('같은 검색 필터와 갱신 신호를 쓰고 비교 보류와 미집계를 각각 안내한다', async () => {
  useResource.mockReturnValue({ data: ref({ jobs: {
    volume: { state: 'provisional', as_of: '2026-12-28T15:00:00Z', lag_seconds: 0 },
    quality: { state: 'missing' }, trend: { state: 'error' },
  } }) })
  const html = await renderToString(createSSRApp(SearchFreshness))
  const [path, signal] = useResource.mock.calls[0]
  expect(path()).toBe('admin/freshness/search?' + searchQuery.value)
  expect(signal).toBe(refreshVersion)
  for (const word of ['00:00', '잠정', '지연 0초', '참고용', '확정 비교 보류', '미집계', '조회 실패']) {
    expect(html).toContain(word)
  }
})

it('비교 구간의 작업 정보 누락과 검색량 지연의 기준을 표시한다', async () => {
  useResource.mockReturnValue({ data: ref({ jobs: {
    volume: { state: 'delayed', previous_state: 'missing', comparable: false, lag_seconds: 3000 },
  } }) })
  const html = await renderToString(createSSRApp(SearchFreshness))
  expect(html).toContain('비교 구간 · 미집계 또는 작업 정보 없음')
  expect(html).toContain('06시 10분')
  expect(html).toContain('확정 비교 보류')
})

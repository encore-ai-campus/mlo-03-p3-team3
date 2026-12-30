import { createSSRApp, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it, vi } from 'vitest'
import { useReport } from '../../src/api/admin/reports'
import Search from '../../src/views/admin/pages/search.vue'

vi.mock('../../src/api/admin/reports', () => ({ useReport: vi.fn() }))

const ranking = { word: '커피', before: 8, volume: 10, growth: 25, rising: false, empty: 2, zero_rate: 20, clicks: 0 }
const quality = {
  ...ranking, quality_state: 'final', quality_searches: 10, quality_zero_results: 2,
  clicks: 5, clicked_searches: 4, reacted_searches: 1, click_rate: 50, reaction_rate: 25,
}

async function show(row, error = '') {
  const data = row ? { items: [row], available: true } : { items: [], available: false }
  useReport.mockReturnValue({ data: ref(error ? null : data), error: ref(error), busy: ref(false), reload: vi.fn() })
  return renderToString(createSSRApp(Search))
}
const cells = html => [...html.matchAll(/<td[^>]*>(.*?)<\/td>/g)].map(m => m[1].replace(/<[^>]*>/g, ''))

it('검색 10건 중 무결과 2건, 클릭한 검색 4건, 실제 클릭 5회, 반응 1건을 구분한다', async () => {
  const html = await show(quality)
  expect(useReport).toHaveBeenCalledWith('keywords')
  expect(cells(html)).toEqual(['커피', '8 → 10', '25%', '20%', '5', '50%', '25%', '확정'])
  expect(html).toContain('클릭한 검색')
  expect(html).toContain('4건')
  expect(html).toContain('반응한 검색')
  expect(html).toContain('1건')
  expect(html).toContain('10분')
  expect(html).toContain('30분')
})

it('잠정 품질 건수가 순위와 달라도 각 기준으로 표시한다', async () => {
  const html = await show({ ...quality, quality_state: 'provisional', volume: 12, empty: 3, growth: 50 })
  expect(cells(html)).toEqual(['커피', '8 → 12', '50%', '20%', '5', '50%', '25%', '잠정'])
  expect(html).toContain('순위 집계는 검색 12건, 무결과 3건')
  expect(html).toContain('10건')
  expect(html).toContain('2건')
})

it('클릭이 없는 0%와 비율을 계산할 대상이 없는 경우를 구분한다', async () => {
  const none = { ...quality, clicks: 0, clicked_searches: 0, reacted_searches: 0, click_rate: 0, reaction_rate: null }
  expect(cells(await show(none)).slice(4)).toEqual(['0', '0%', '분모 없음', '확정'])
  const empty = { ...none, empty: 10, quality_zero_results: 10, zero_rate: 100, click_rate: null }
  expect(cells(await show(empty)).slice(3)).toEqual(['100%', '0', '분모 없음', '분모 없음', '확정'])
  const zero = await show({ ...empty, quality_searches: 0, quality_zero_results: 0, zero_rate: null })
  expect(cells(zero)[3]).toBe('분모 없음')
  expect(zero).not.toContain('max="0"')
})

it.each([[undefined, '미집계'], ['missing', '미집계'], ['error', '조회 오류']])(
  '품질 상태 %s인 경우 기존 순위와 무결과율은 남기고 과거 클릭값은 숨긴다', async (state, label) => {
    const html = await show({ ...ranking, quality_state: state })
    expect(cells(html)).toEqual(['커피', '8 → 10', '25%', '20%', '—', '—', '—', label])
    expect(html).not.toContain('클릭한 검색')
    expect(html).toContain('순위 집계')
  },
)

it('전체 미집계와 조회 실패를 구분한다', async () => {
  expect(await show()).toContain('아직 집계된 공개 검색어가 없습니다.')
  const html = await show(null, '조회하지 못했습니다.')
  expect(html).toContain('role="alert"')
  expect(html).toContain('다시 시도')
  expect(html).not.toContain('검색어 순위')
})

it('일부 시간만 집계한 경우 확정 표시 없이 실제로 측정한 수치를 제공한다', async () => {
  const html = await show({ ...quality, quality_state: 'partial' })
  expect(cells(html).slice(-4)).toEqual(['5','50%','25%','일부 집계'])
  expect(html).toContain('클릭 5회 · 일부 집계')
})

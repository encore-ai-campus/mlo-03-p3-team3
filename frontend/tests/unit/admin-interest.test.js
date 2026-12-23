import { createSSRApp, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it, vi } from 'vitest'
import { useReport } from '../../src/api/admin/reports'
import ContentInterest from '../../src/components/admin/ContentInterest.vue'

vi.mock('../../src/api/admin/reports', () => ({ useReport: vi.fn() }))

const empty = { high: [], quiet: [], skipped: [] }
const row = { content_type: 'text', exposures: 1200, dwell_ms: 4240, interest_rate: 38.5, skip_rate: 12, completion_rate: null }
async function show(state) {
  const { data = null, error = '', busy = false } = state
  useReport.mockReturnValue({ data: ref(data), error: ref(error), busy: ref(busy), reload: vi.fn() })
  return renderToString(createSSRApp(ContentInterest))
}
const cells = markup => [...markup.matchAll(/<td[^>]*>(.*?)<\/td>/g)].map(x => x[1])

it('유형별 값과 관심이 높은 글을 보여 준다', async () => {
  const markup = await show({ data: { from: '2026-12-21', to: '2026-12-22', types: [row],
    posts: { ...empty, high: [{ ...row, id: 7, title: '오래 본 글', likes: 3 }] } } })
  expect(useReport).toHaveBeenCalledWith('content/interest')
  expect(cells(markup)).toEqual(['텍스트', '1,200', '4.2초', '38.5%', '12%', '—',
    '오래 본 글', '텍스트', '1,200', '4.2초', '38.5%', '12%', '3'])
})

it('데이터가 모자라면 0이 아니라 데이터 부족으로 표시한다', async () => {
  const markup = await show({ data: { from: '2026-12-21', to: '2026-12-22', posts: empty,
    types: [{ content_type: 'video', exposures: 9, dwell_ms: null, interest_rate: null, skip_rate: null, completion_rate: null }] } })
  expect(cells(markup)).toEqual(['영상', '9', ...Array(4).fill('데이터 부족')])
  expect(markup).toContain('표시 조건을 충족한 게시글이 없습니다.')
})

it('불러오는 중, 오류, 빈 결과를 구분한다', async () => {
  expect(await show({ busy: true })).toContain('불러오는 중…')
  expect(await show({ error: '조회하지 못했습니다.' })).toContain('role="alert"')
  const none = await show({ data: { from: '2026-12-21', to: '2026-12-22', types: [], posts: empty } })
  expect(none).toContain('체류 시간이 아직 집계되지 않았습니다.')
  expect(none).not.toContain('게시글별 관심도')
})

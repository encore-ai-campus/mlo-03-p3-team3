import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it } from 'vitest'
import SearchWarning from '../../src/components/admin/SearchWarning.vue'

const render = report => renderToString(createSSRApp(SearchWarning, {report}))

it('영향받은 날짜와 지표만 표시하고 원문·식별자를 출력하지 않는다', async () => {
  const html = await render({ quality_warning: { affected: [
    { day: '2026-12-28', metrics: ['quality'], term: '미승인원문', user_id: 98765 },
  ] } })
  expect(html).toContain('2026-12-28 · 검색 품질')
  expect(html).not.toMatch(/미승인원문|98765|검색량|기간 비교/)
  expect(await render({quality_checks:'unchecked'})).toContain('검사 기록 없음')
  expect(await render({quality_checks:'pass'})).toContain('검사 통과')
})

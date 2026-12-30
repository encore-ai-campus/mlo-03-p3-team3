import { createSSRApp, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it, vi } from 'vitest'
import { useResource } from '../../src/api/admin/resource'
import { refreshVersion } from '../../src/api/admin/filters'
import KeywordTrends from '../../src/components/admin/KeywordTrends.vue'
vi.mock('../../src/api/admin/resource', () => ({ useResource:vi.fn() }))

async function render(state,initial) {
  const item = { term:'축구', doc_count:15, unique_authors:5, tfidf_score:18, growth_rate:0.5, status:'rising' }
  const series = [
    { bucket_start:'2026-12-28T15:00:00Z', items:[item], state:'provisional', visible_terms:1 },
    { bucket_start:'2026-12-28T16:00:00Z', items:[], state:'final', visible_terms:0 },
    { bucket_start:'2026-12-28T17:00:00Z', items:[], state:'missing', visible_terms:null },
  ]
  const data=ref({series,granularity:'hour',freshness:{state,lag_seconds:3600}})
  useResource.mockReturnValue({data, busy:ref(false), error:ref(''),reload:vi.fn()})
  return renderToString(createSSRApp(KeywordTrends,{ initial }))
}

it('구간별 공개 항목이 없는 경우와 지연 및 미집계를 구분한다', async () => {
  const html=await render('partial','content')
  const [path,tick]=useResource.mock.calls.at(-1)
  expect(path()).toContain('source=content')
  expect(tick).toBe(refreshVersion)
  for (const word of ['공개 키워드 0개','자료 없음','15건 · 5명','급상승 50.0%','60분 지연','잠정','일부 미집계','00:00']) expect(html).toContain(word)
})
it('오류 시 다시 시도할 수 있다', async () => {
  expect(await render('error','search')).toContain('다시 시도')
})

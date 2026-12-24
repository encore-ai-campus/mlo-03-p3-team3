import { createSSRApp, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it, vi } from 'vitest'
import { refreshVersion } from '../../src/api/admin/filters'
import { useResource } from '../../src/api/admin/resource'
import ContentSurge from '../../src/components/admin/ContentSurge.vue'

vi.mock('../../src/api/admin/resource', () => ({ useResource: vi.fn() }))

const post = { id: 7, title: '갑자기 뜬 글', window_end: '2026-12-24T03:05:00Z', viewers: 1200, interested: 30, usual: 4 }
async function show(state) {
  const { data = null, error = '', busy = false } = state
  useResource.mockReturnValue({ data: ref(data), error: ref(error), busy: ref(busy), reload: vi.fn() })
  return renderToString(createSSRApp(ContentSurge))
}
const cells = markup => [...markup.matchAll(/<td[^>]*>(.*?)<\/td>/g)].map(x => x[1])

it('급증한 글을 평소와 비교해 보여 주고 새로고침을 따른다', async () => {
  const markup = await show({ data: { state: 'ready', latest: '2026-12-24T03:06:00Z', posts: [post] } })
  const [path, refresh] = useResource.mock.lastCall
  expect(path()).toBe('admin/content/surge')
  expect(refresh).toBe(refreshVersion)
  expect(cells(markup)).toEqual(['갑자기 뜬 글', '12. 24. 12:05', '30명', '4.0명', '7.5배', '1,200명'])
  expect(markup).not.toContain('최근 30분')
})

it('시작 전, 새 집계 없음, 급증 없음을 구분한다', async () => {
  const missing = await show({ data: { state: 'missing', latest: null, posts: [] } })
  expect(missing).toContain('아직 시작되지 않았습니다.')
  expect(missing).not.toContain('급증한 게시글이 없습니다.')
  const latest = '2026-12-24T03:06:00Z'
  expect(await show({ data: { state: 'quiet', latest, posts: [] } })).toContain('집계가 멈춘 상태')
  const none = await show({ data: { state: 'ready', latest, posts: [] } })
  expect(none).toContain('급증한 게시글이 없습니다.')
  expect(none).not.toContain('멈춘')
})

it('조회 오류를 알린다', async () => {
  expect(await show({ error: '잠시 후 다시 시도해 주세요.' })).toContain('role="alert"')
})

import { createSSRApp, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it, vi } from 'vitest'
import { useResource } from '../../src/api/admin/resource'
import Appeals from '../../src/views/admin/pages/appeals.vue'

vi.mock('../../src/api/admin/resource', () => ({ useResource: vi.fn() }))
vi.mock('../../src/components/admin/DirectoryView.vue', () => ({ default: { render: () => null } }))

async function show(data) {
  useResource.mockReturnValue({ data: ref(data), error: ref(''), busy: ref(false), reload: vi.fn() })
  const html = await renderToString(createSSRApp(Appeals))
  expect(useResource.mock.lastCall[0]()).toBe('admin/quality')
  return html
}

it('배치 기준일과 적중·사건·확정·오탐을 순서대로 표시한다', async () => {
  const html = await show({
    through: '2026-12-29',
    policies: { N01: { hits: 9, incidents: 4, actioned: 2, dismissed: 0 } },
  })
  expect(html).toContain('2026-12-29')
  expect(html).toContain('오탐')
  expect([...html.matchAll(/<td[^>]*>(.*?)<\/td>/g)].map(m => m[1])).toEqual(['N01', '9', '4', '2', '0'])
})

it('배치 전에는 기존 조치·기각 결과만 표시한다', async () => {
  const html = await show({ policies: { N01: { actioned: 1, dismissed: 2 } } })
  expect(html).toContain('기각')
  expect(html).not.toContain('적중')
  expect(html).not.toContain('오탐')
})

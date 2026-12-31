import { createSSRApp, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it, vi } from 'vitest'
import { useResource } from '../../src/api/admin/resource'
import Posts from '../../src/views/admin/pages/posts.vue'

vi.mock('../../src/api/admin/resource', () => ({ useResource: vi.fn() }))
vi.mock('../../src/components/admin/IncidentQueue.vue', () => ({ default: { render: () => null } }))
vi.mock('../../src/components/admin/DirectoryView.vue', () => ({ default: { render: () => null } }))
vi.mock('../../src/components/admin/ActionForm.vue', () => ({ default: { render: () => null } }))

function quality(data, error = '') {
  useResource.mockReturnValue({ data: ref(data), error: ref(error), busy: ref(false), reload: vi.fn() })
}

it('콘텐츠 관제에 배치 기준일과 탐지 사건 품질을 표시한다', async () => {
  quality({ through:'2026-12-30', policies:{N01:{hits:8,incidents:3,actioned:2,dismissed:1}} })
  const html = await renderToString(createSSRApp(Posts))
  expect(useResource.mock.lastCall[0]()).toBe('admin/quality')
  expect(html).toContain('콘텐츠 안전 관제')
  expect(html).toContain('2026-12-30')
  expect([...html.matchAll(/<td[^>]*>(.*?)<\/td>/g)].map(m=>m[1]))
    .toEqual(['N01','8','3','2','1'])
})

it('집계 API 오류를 재시도할 수 있다', async () => {
  quality(null, '조회 실패')
  const html = await renderToString(createSSRApp(Posts))
  expect(html).toContain('조회 실패')
  expect(html).toContain('다시 시도')
})

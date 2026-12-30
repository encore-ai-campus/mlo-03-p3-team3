import { createSSRApp, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it, vi } from 'vitest'
import { reviewTopic } from '../../src/api/admin/gaps'
import { api } from '../../src/api/admin/session'
import GapsPage from '../../src/components/admin/ContentGaps.vue'

const item = {id: 4, term: '등산', searches: 15, posts: 0, content_state: 'empty', zero_rate: 0.25,
  review_status: 'pending', reviewed_at: null, computed_at: '2025-01-05T01:30:30.005Z'}
const paths = []
vi.mock('../../src/api/admin/session', () => ({ api: vi.fn() }))
vi.mock('../../src/api/admin/resource', () => ({
  useResource: path => {
    paths.push(path())
    return {data: ref({items: [item, {...item, id: 5, term: '겨울', content_state: 'missing'},
      {...item, id: 6, term: '습지', content_state: 'protected'}]}), error: '', busy: false, reload: vi.fn()}
  },
}))

async function render(role) {
  const app = createSSRApp(GapsPage)
  app.provide('consoleRole', ref(role))
  app.provide('notify', vi.fn())
  return renderToString(app)
}

it('분석가는 지표와 보호 사유를 보지만 심사할 수 없다', async () => {
  const html = await render('analyst')
  expect(paths.at(-1)).toMatch(/^admin\/trends\/gaps\?day=/)
  for (const text of ['25%', '소수 작성자 보호', '원천 미집계', '>0</td>']) expect(html).toContain(text)
  expect(html).not.toContain('aria-label="등산 심사"')
})

it('운영자는 심사만, 관리자는 수치와 심사를 모두 제공한다', async () => {
  const operator = await render('operator')
  expect(paths.at(-1)).toMatch(/^admin\/trends\/topics\?day=/)
  expect(operator).toContain('aria-label="등산 심사"')
  expect(operator).not.toContain('25%')
  const admin = await render('admin')
  expect(admin).toContain('aria-label="등산 심사"')
  expect(admin).toContain('25%')
})

it('심사 시 검색어 대신 주제 번호와 조회 당시 심사·집계 시각을 전송한다', async () => {
  await reviewTopic(item, 'held', '  내용 확인  ')
  expect(api).toHaveBeenCalledWith('admin/trends/topics/4', {
    method: 'PATCH', body: {review_status: 'held', expected_status: 'pending', expected_reviewed_at: null,
      expected_computed_at: item.computed_at, reason: '내용 확인'},
  })
})

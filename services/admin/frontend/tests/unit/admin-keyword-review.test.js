import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it, vi } from 'vitest'
import { reviewKeyword } from '../../src/api/admin/keywords'
import { api } from '../../src/api/admin/session'
import KeywordReview from '../../src/components/admin/KeywordReview.vue'
import KeywordsPage from '../../src/views/admin/pages/keywords.vue'

vi.mock('../../src/api/admin/session', () => ({ api: vi.fn() }))
vi.mock('../../src/api/admin/resource', () => ({
  useResource: path => ({
    data: {items: [{ id: 30, word: '커피', review_status: 'pending' }]},
    error: '', busy: false, reload: vi.fn(), path: path(),
  }),
}))

const item = { id: 30, word: '커피', review_status: 'pending', masked: false, reviewed_at: null }

it('검색어 심사 목록에 상태 필터와 상세 동작, 감사 기록 링크를 표시한다', async () => {
  const html = await renderToString(createSSRApp(KeywordsPage))
  expect(html).toContain('aria-label="검색어 30 상세"')
  expect(html).toContain('커피')
  expect(html).toContain('href="#audit"')
  for (const status of ['pending', 'approved', 'rejected', 'excluded']) {
    expect(html).toContain('value="' + status + '"')
  }
})

it('이미 선택한 상태와 가린 검색어의 승인 동작은 제공하지 않는다', async () => {
  const render = row => renderToString(createSSRApp(KeywordReview, { item: row }))
  const pending = await render(item)
  expect(pending).toContain('>승인</button>')
  expect(pending).not.toContain('>대기</button>')
  expect(pending).toContain('maxlength="500"')
  const masked = await render({ ...item, masked: true, word: '노출금지' })
  expect(masked).not.toContain('노출금지')
  expect(masked).not.toContain('>승인</button>')
  expect(masked).toContain('>제외</button>')
  const approved = await render({ ...item, review_status: 'approved' })
  expect(approved).not.toContain('>승인</button>')
  expect(approved).toContain('>대기</button>')
})

it('검색어 본문은 보내지 않고 조회 당시 상태와 밀리초 시각을 그대로 보낸다', async () => {
  for (const reviewed_at of [null, '2026-12-29T11:30:00.934Z']) {
    await reviewKeyword({ ...item, reviewed_at }, 'approved', '  기준 충족  ')
    expect(api).toHaveBeenLastCalledWith('admin/search-keywords/30', {
      method: 'PATCH',
      body: { review_status: 'approved', expected_status: 'pending', expected_reviewed_at: reviewed_at, reason: '기준 충족' },
    })
  }
})

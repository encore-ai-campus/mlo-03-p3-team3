import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it, vi } from 'vitest'
import AuditPage from '../../src/views/admin/pages/audit.vue'
import ReportsPage from '../../src/views/admin/pages/reports.vue'

vi.mock('../../src/api/admin/resource', () => ({
  useResource: () => ({
    data: { items: [{ id: 43, target_id: 10, status: 'received', reason_code: 'spam',
      actor: 'tester', action: 'hide', target_type: 'post', reason: '상세에서만 표시' }] },
    busy: false,
    error: '',
    reload: vi.fn(),
  }),
}))

it('작은 화면에서도 신고 대상과 상태를 구분하고 상세 버튼을 찾을 수 있다', async () => {
  const markup = await renderToString(createSSRApp(ReportsPage))
  expect(markup).toContain('data-title="게시글 번호"')
  expect(markup).toContain('도배·광고')
  expect(markup).toContain('aria-label="게시글 신고 43 상세"')
})

it('운영 기록 목록은 담당자와 조치를 보여 주고 상세 사유를 생략한다', async () => {
  const markup = await renderToString(createSSRApp(AuditPage))
  expect(markup).toContain('data-title="담당자"')
  expect(markup).toContain('tester')
  expect(markup).toContain('숨김')
  expect(markup).not.toContain('상세에서만 표시')
})

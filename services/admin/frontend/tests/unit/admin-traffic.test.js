import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it, vi } from 'vitest'
import { useReport } from '../../src/api/admin/reports'
import TrafficPage from '../../src/views/admin/pages/traffic.vue'

vi.mock('../../src/api/admin/reports', () => ({ useReport: vi.fn() }))

it('이용자 트래픽은 같은 조건으로 갱신을 요청하고 활동 집계를 카드와 히트맵에 표시한다', async () => {
  useReport.mockReturnValue({
    data: {
      latest: { active_users: 23, active_5m: 5, sessions: 37, feed_views: 101 },
      heat: [[17]],
    },
    error: '',
    busy: false,
    reload: vi.fn(),
  })

  const markup = await renderToString(createSSRApp(TrafficPage))

  expect(useReport).toHaveBeenCalledExactlyOnceWith('members', { refreshOnSameQuery: true })
  for (const value of [23, 5, 37, 101]) {
    expect(markup).toMatch(new RegExp('<strong[^>]*>' + value + '</strong>'))
  }
  expect(markup).toContain('data-tip="월요일 0시 · 17명"')
})

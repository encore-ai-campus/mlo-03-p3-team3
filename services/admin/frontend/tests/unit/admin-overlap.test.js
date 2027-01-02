import { createSSRApp, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it, vi } from 'vitest'
import { useResource } from '../../src/api/admin/resource'
import AdOverview from '../../src/views/admin/pages/adoverview.vue'
import Statistics from '../../src/views/admin/pages/statistics.vue'
import Traffic from '../../src/views/admin/pages/traffic.vue'
import AdvertiserForm from '../../src/components/admin/AdvertiserForm.vue'
import { useReport } from '../../src/api/admin/reports'

vi.mock('../../src/api/admin/resource', () => ({ useResource: vi.fn() }))
vi.mock('../../src/api/admin/reports', () => ({ useReport: vi.fn() }))

const state = data => ({ data: ref(data), error: ref(''), busy: ref(false), reload: vi.fn() })
const render = page => renderToString(createSSRApp(page))
async function overview(campaigns, creatives) {
  useResource.mockClear()
  useResource.mockReturnValue(state({ days: 7, campaigns: { ACTIVE: 2 }, waiting: { campaigns, creatives }, served: 10, spend: 100, balance: 900, daily: [{ date: '2026-12-30', served: 10 }] }))
  return render(AdOverview)
}

it('광고 현황은 심사 대기 수만 보여 주고 심사할 화면으로 보낸다', async () => {
  expect(await overview(1, 2)).toMatch(/<a[^>]*href="#adflow"[^>]*>(?:(?!<\/a>).)*심사 대기/)
  expect(useResource.mock.calls.map(([path]) => path())).toEqual(['admin/ads/dashboard?days=7'])
  // 광고 처리는 캠페인만 보여 준다. 소재만 남았을 때 그리로 보내면 처리할 것이 없다.
  expect(await overview(0, 2)).toContain('href="#ads"')
  expect(await overview(0, 0)).toContain('href="#adflow"')
})

it('시간대별 활동 집계는 이용자 트래픽에서 보고 회원 통계에서 그리로 간다', async () => {
  const number = { value: 1, previous: 1 }
  useReport.mockReturnValue(state({ total: 3, states: { active: 3 }, joined: number, withdrawn: 0, series: [], heat: [[3]], latest: {} }))
  const members = await render(Statistics)
  expect(members).not.toContain('요일·시간대별 활동')
  expect(members).toContain('href="#traffic"')
  expect(await render(Traffic)).toContain('요일·시간대별 활동')
})

it('광고주 화면 한 곳에서 회원 등록과 새 계정 만들기를 고른다', async () => {
  const html = await render(AdvertiserForm)
  expect(html).toContain('가입한 회원 등록')
  expect(html).toContain('새 계정 만들기')
  expect(html).not.toContain('type="email"')
})

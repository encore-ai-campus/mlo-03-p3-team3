import { expect, it } from 'vitest'
import { campaignSteps, decisions, reportRange } from '../../src/views/admin/ads'

it('심사 상태마다 할 수 있는 결정만 준다', () => {
  const keys = status => decisions(status).map(([key]) => key)
  expect(keys('pending')).toEqual(['approved', 'rejected'])
  expect(keys('approved')).toEqual(['suspended'])
  expect(keys('suspended')).toEqual(['approved', 'rejected'])
  expect(keys('rejected')).toEqual([])
})

it('끝난 캠페인에는 할 수 있는 조치가 없다', () => {
  const keys = status => campaignSteps(status).map(([key]) => key)
  expect(keys('active')).toEqual(['pause', 'end'])
  expect(keys('paused')).toEqual(['resume', 'end'])
  expect(keys('draft')).toEqual(['end'])
  expect(keys('ended')).toEqual([])
})
it('성과 기간은 한국 시간 어제까지 하루 단위로 고른다', () => {
  // 한국 시간 12월 29일 0시 30분
  expect(reportRange(7, Date.parse('2026-12-28T15:30:00Z'))).toEqual({
    from: '2026-12-21T15:00:00.000Z', to: '2026-12-28T15:00:00.000Z',
  })
})

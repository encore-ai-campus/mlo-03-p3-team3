import { expect, it } from 'vitest'
import { campaignSteps, decisions, reportRange, stopSteps, targetText } from '../../src/views/admin/ads'

it('심사 상태마다 할 수 있는 결정만 준다', () => {
  const keys = status => decisions(status).map(([key]) => key)
  expect(keys('pending')).toEqual(['approved', 'rejected'])
  expect(keys('approved')).toEqual(['suspended'])
  expect(keys('suspended')).toEqual(['approved', 'rejected'])
  expect(keys('rejected')).toEqual([])
  expect(keys('draft')).toEqual([])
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

it('강제 중단한 캠페인은 해제만, 끝난 캠페인은 아무것도 할 수 없다', () => {
  const keys = item => stopSteps(item).map(([key]) => key)
  expect(keys({ delivery_status: 'ACTIVE', suspended_at: null })).toEqual(['suspend'])
  expect(keys({ delivery_status: 'SUSPENDED', suspended_at: '2026-12-28T00:00:00Z' })).toEqual(['restore'])
  // 광고주가 정지돼 멈춘 캠페인은 캠페인 자체를 중단한 것이 아니다.
  expect(keys({ delivery_status: 'SUSPENDED', suspended_at: null })).toEqual(['suspend'])
  expect(keys({ delivery_status: 'ENDED', suspended_at: null })).toEqual([])
})

it('대상을 말로 적는다', () => {
  expect(targetText([])).toBe('모든 회원')
  expect(targetText([{ type: 'tag', name: '카페' }, { type: 'interest', id: 'pets', name: '반려동물' }])).toBe('#카페, 반려동물에 관심 있는 회원')
})

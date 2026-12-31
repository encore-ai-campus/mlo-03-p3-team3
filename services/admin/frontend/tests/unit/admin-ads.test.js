import { expect, it } from 'vitest'
import { campaignSteps, decisions, invalidText, isTired, missingDays, reportRange, rowName, settleText, stopSteps, targetText } from '../../src/views/admin/ads'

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

it('성과 행은 이름으로 적고, 이름이 없는 옛 응답은 번호로 적는다', () => {
  expect(rowName('소재', { id: 7, name: '가을 라떼' })).toBe('가을 라떼')
  expect(rowName('소재', { id: 7 })).toBe('소재 #7')
  expect(rowName('소재', { id: null, name: null })).toBe('미연결')
})

it('자료가 생기기 전의 날은 빠진 날로 세지 않는다', () => {
  const missing_days = ['2026-12-27', '2026-12-30']
  expect(missingDays({ missing_days, since: '2026-12-29' })).toEqual(['2026-12-30'])
  expect(missingDays({ missing_days })).toEqual(missing_days)
})

it('전환이 확정된 날까지만 확정이라고 적는다', () => {
  expect(settleText({ total: { final: true } })).toBe('전환 확정')
  expect(settleText({ total: { final: false } })).toBe('전환 집계 중')
  expect(settleText({ total: { final: false }, final_until: '2026-12-22' })).toBe('전환 집계 중 · 2026-12-22 송출분까지 확정')
})

it('무효 클릭의 까닭을 적고 모르는 검토 후보는 0명으로 적지 않는다', () => {
  const row = { invalid: 6, repeated: 4, duplicated: 2, reversed: 0 }
  expect(invalidText({ ...row, review_count: null })).toBe('무효 클릭 6건 · 반복 4건 · 같은 노출 중복 2건 · 과금 취소 0건')
  expect(invalidText({ ...row, review_count: 0 })).toContain('검토 후보 0명')
})

it('소재를 바꿀 때인지는 서버의 판단을 먼저 따른다', () => {
  expect(isTired({ fatigue: { review: true }, fatigue_drop: 42.5 })).toBe(true)
  expect(isTired({ fatigue: { review: false }, fatigue_drop: 30.1 })).toBe(false)
  expect(isTired({ fatigue_drop: 42.5 })).toBe(true)
  expect(isTired({ fatigue: null, fatigue_drop: null })).toBe(false)
})

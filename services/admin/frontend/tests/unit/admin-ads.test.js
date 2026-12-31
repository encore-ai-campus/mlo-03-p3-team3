import { expect, it } from 'vitest'
import { campaignSteps, childLevel, decisions, freshness, isTired, missingDays, pendingText, reportRange, rowName, settleText, sortRows, stopSteps, targetText, tiredText } from '../../src/views/admin/ads'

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
  // 오늘의 잠정값까지
  expect(reportRange(7, Date.parse('2026-12-28T15:30:00Z'), true).to).toBe('2026-12-29T15:00:00.000Z')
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
  expect(settleText({ total: { final: false }, final_until: '2026-12-22' })).toBe('전환 집계 중 · 2026-12-22에 내보낸 광고까지 확정')
})

it('이름이나 번호로 찾고, 모르는 값은 정렬해도 맨 뒤에 둔다', () => {
  const rows = [{ id: 1, name: '모아커피', spend: null }, { id: 2, name: '가온빵집', spend: 100 }, { id: 3, spend: 300 }]
  const ids = (word, key, down) => sortRows(rows, '광고주', word, { key, down }).map(row => row.id)
  expect(ids('', 'spend', true)).toEqual([3, 2, 1])
  expect(ids('', 'spend', false)).toEqual([2, 3, 1])
  expect(ids('', 'name', false)).toEqual([2, 3, 1])
  expect(ids('커피', 'spend', true)).toEqual([1])
  expect(ids('#3', 'spend', true)).toEqual([3])
})

it('광고주에서 소재까지 한 단계씩 내려간다', () => {
  expect(['advertiser', 'campaign', 'group', 'creative'].map(childLevel)).toEqual(['campaign', 'group', 'creative', null])
})

it('집계가 늦은 것과 끝난 것을 글자로 나눈다', () => {
  const day = (partition_dt, status) => ({ partition_dt, status })
  expect(freshness({ days: [day('2026-12-30', 'success'), day('2026-12-29', 'missing')] })).toEqual({ label: '최신', tone: 'ok', text: '2026-12-30까지 집계 · 2일 중 1일 완료' })
  expect(freshness({ days: [day('2026-12-30', 'missing'), day('2026-12-29', 'success')] })).toMatchObject({ label: '수집 늦음', text: '2026-12-29까지 집계 · 2일 중 1일 완료' })
  expect(freshness({ days: [day('2026-12-30', 'failed')] })).toMatchObject({ label: '집계 실패', text: '이 기간에 집계된 날 없음 · 1일 중 0일 완료' })
})

it('소재를 바꿀 때인지는 서버의 판단을 먼저 따른다', () => {
  expect(isTired({ fatigue: { review: true }, fatigue_drop: 42.5 })).toBe(true)
  expect(isTired({ fatigue: { review: false }, fatigue_drop: 30.1 })).toBe(false)
  expect(isTired({ fatigue_drop: 42.5 })).toBe(true)
  expect(isTired({ fatigue: null, fatigue_drop: null })).toBe(false)
  expect([{ fatigue_drop: 42.5 }, { fatigue_drop: 6 }, { fatigue_drop: null }].map(tiredText)).toEqual(['바꿀 때', '이상 없음', '판단 전'])
})

it('빗금 막대가 언제 확정되는지 적는다', () => {
  const bar = (label, provisional, value = 3) => ({ label, provisional, value })
  expect(pendingText([bar('2026-12-29', true), bar('2026-12-30', true)], 0)).toBe('모두 집계 중, 1월 8일쯤 확정')
  expect(pendingText([bar('2026-12-20', false), bar('2026-12-30', true)], 0)).toBe('빗금은 집계 중, 1월 8일쯤 확정')
  expect(pendingText([bar('2026-12-29', true), { label: '2026-12-30' }], 1)).toBe('모두 집계 중, 빠진 날이 채워진 뒤 확정')
  expect(pendingText([bar('2026-12-20', false)], 0)).toBe('')
})

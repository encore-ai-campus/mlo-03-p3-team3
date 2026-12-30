import { expect, it } from 'vitest'
import { changes, named } from '../../src/views/admin/audit'

it('광고 조치와 대상을 한글로 보여 주고 나머지는 기존 이름을 쓴다', () => {
  expect(named('ad.reversal')).toBe('과금 취소')
  expect(named('ad_campaign')).toBe('캠페인')
  expect(named('suspend')).toBe('정지')
})

it('감사 기록에서 바뀐 항목만 읽을 수 있는 값으로 돌려준다', () => {
  expect(changes({ id: 9, name: '겨울', review_status: 'PENDING', review_note: null },
    { id: 9, name: '겨울', review_status: 'APPROVED', review_note: '확인' })).toEqual([
    ['심사', '대기', '승인'], ['심사 의견', '—', '확인'],
  ])
  expect(changes({ balance: 8600 }, { transaction_id: 21, type: 'VIRTUAL_CREDIT', amount: 5000, balance_after: 13600, campaign_id: null }))
    .toEqual([['종류', null, '크레딧 지급'], ['금액', null, '5,000원'], ['잔액', '8,600원', '13,600원']])
  expect(changes({ status: 'active' }, { status: 'paused' })).toEqual([['상태', '진행 중', '멈춤']])
  expect(changes({ handle: 'a', status: 'active' }, { handle: 'a', status: 'suspended' })).toEqual([['상태', '정상', '정지']])
  expect(changes({}, { something_new: 'x' })).toEqual([['something_new', null, 'x']])
})

it('검색어 심사 기록의 조치와 대상, 제외 상태를 표시한다', () => {
  expect(named('keyword.review')).toBe('검색어 심사')
  expect(named('search_keyword')).toBe('검색어')
  expect(changes({ review_status: 'approved' }, { review_status: 'excluded' }))
    .toEqual([['심사', '승인', '제외']])
})

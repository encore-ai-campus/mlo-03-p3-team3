import { expect, it } from 'vitest'
import { adsSite, blockedPosts, draftFrom, STATES } from '../../src/views/ads/promotion'

it('이미 홍보하는 글만 막고 끝났거나 승인되지 않은 글은 다시 고를 수 있다', () => {
  const blocked = blockedPosts([
    { post_id: 1, state: 'in_review' }, { post_id: 2, state: 'active' },
    { post_id: 3, state: 'rejected' }, { post_id: 4, state: 'ended' }, { post_id: null, state: 'active' },
  ])
  expect([...blocked]).toEqual([[1, '검토 중'], [2, '진행 중']])
})

it('게시물로 광고 문구를 채우고 글자 수를 넘기지 않는다', () => {
  const post = { title: '가'.repeat(60), content: '본문 '.repeat(100), tags: ['카페'] }
  const draft = draftFrom(post)
  expect(draft.headline).toHaveLength(40)
  expect(draft.body.length).toBeLessThanOrEqual(200)
  expect(draft).toMatchObject({ audience: 'all', days: 7 })
})

it('승인되지 않은 광고는 냈던 문구에서 이어서 고친다', () => {
  const post = { title: '제목', content: '본문', tags: [] }
  const before = { headline: '낸 제목', body: '낸 본문', days: 14, state: 'rejected' }
  expect(draftFrom(post, before)).toEqual({ headline: '낸 제목', body: '낸 본문', audience: 'all', days: 14 })
})

it('서버가 주는 상태마다 문구가 있다', () => {
  for (const state of ['in_review', 'rejected', 'ready', 'active', 'paused', 'ended']) expect(STATES[state].label).toBeTruthy()
})

it('광고주 사이트 주소는 SNS 주소에서 만들고 로컬 설정을 우선한다', () => {
  expect(adsSite('www.mytmi.kro.kr')).toBe('https://ads.mytmi.kro.kr')
  expect(adsSite('localhost', 'http://localhost:15175')).toBe('http://localhost:15175')
})

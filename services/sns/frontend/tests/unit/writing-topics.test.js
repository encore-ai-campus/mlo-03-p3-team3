import { afterEach, expect, it, vi } from 'vitest'
import { composeTags, stillApproved, typedOnly, withTopic } from '../../src/views/posts/writingTopics'

const topic = { id: 5, label: '겨울 캠핑' }
afterEach(() => vi.unstubAllGlobals())

it('제목과 본문만 수정하면 공백이 있는 주제를 포함한 태그 5개가 그대로 유지된다', () => {
  const saved = withTopic(['첫눈', '간식', '산', '여행'], topic)
  expect(composeTags(saved.join(' '), '바뀐 본문 #첫눈', saved)).toEqual(saved)
})

it('태그를 직접 바꾸면 기존 주제를 제거하고 본문 태그와 중복 없이 합친다', () => {
  const saved = withTopic(['첫눈'], topic)
  expect(composeTags('겨울 #캠핑,산', '본문 #캠핑 #간식', saved)).toEqual(['겨울', '캠핑', '산', '간식'])
})

it('주제를 바꾸거나 취소해도 직접 쓴 태그와 본문 태그는 변하지 않는다', () => {
  const tags = Object.freeze(['첫눈', '간식'])
  expect(withTopic(tags, topic)).toEqual(['첫눈', '간식', '겨울 캠핑'])
  expect(withTopic(tags, { label: '#첫눈' })).toEqual(tags)
  expect(withTopic(tags, null)).toEqual(tags)
  expect(withTopic(['1','2','3','4','5'], topic).length).toBeGreaterThan(5)
})
it('검색과 분리된 글감 API로 공유 직전 승인 철회와 오류를 확인한다', async () => {
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  for (const [items, ok] of [[[topic], true], [[], false], [[{ ...topic, label:'변경' }], false]]) {
    fetch.mockResolvedValueOnce(Response.json({items}))
    expect(await stillApproved(topic)).toBe(ok)
  }
  fetch.mockRejectedValueOnce(new Error('실패'))
  expect(await stillApproved(topic)).toBe(false)
  expect(fetch.mock.calls.every(([url]) => url === '/api/trends/topics?period=day')).toBe(true)
})

it('수정할 때 본문에 적은 태그는 태그 칸에 채우지 않아, 본문에서 지우면 개수에서도 빠진다', () => {
  const saved = typedOnly(['목_주를찾습니다', '겨울 캠핑', '원'], '#목_주를찾습니다 #원')
  expect(saved).toEqual(['겨울 캠핑'])
  expect(composeTags(saved.join(' '), '#관리자목_주를찾습니다 #원', saved)).toEqual(['겨울 캠핑', '관리자목_주를찾습니다', '원'])
})

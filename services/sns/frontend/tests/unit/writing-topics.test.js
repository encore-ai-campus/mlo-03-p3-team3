import { afterEach, expect, it, vi } from 'vitest'
import { stillApproved, withTopic } from '../../src/views/posts/writingTopics'

const topic = { id: 5, label: '겨울 캠핑' }
afterEach(() => vi.unstubAllGlobals())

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

import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { beginPageLoad, clearPageLoad, pageStatus, trackPageRead } from '../../src/stores/pageLoad'

beforeEach(() => {
  vi.useFakeTimers()
})
afterEach(() => {
  clearPageLoad()
  vi.useRealTimers()
})

it('느린 조회가 모두 끝날 때까지 표시한다', async () => {
  beginPageLoad()
  const slow = Promise.withResolvers()
  const result = trackPageRead(() => slow.promise)
  await trackPageRead(() => Promise.resolve())
  vi.advanceTimersByTime(299)
  expect(pageStatus.value).toBe('')
  vi.advanceTimersByTime(1)
  expect(pageStatus.value).toBe('loading')
  slow.resolve()
  await result
  expect(pageStatus.value).toBe('')
})

it('빠른 응답과 백그라운드 조회는 표시하지 않는다', async () => {
  beginPageLoad()
  await trackPageRead(() => Promise.resolve())
  await nextTick()
  await expect(trackPageRead(() => Promise.reject(new Error()))).rejects.toThrow()
  vi.advanceTimersByTime(500)
  expect(pageStatus.value).toBe('')
})

it('이전 화면의 실패는 무시하고 현재 연결 실패만 알린다', async () => {
  beginPageLoad()
  const old = trackPageRead(() => Promise.reject(new Error()))
  beginPageLoad()
  await Promise.allSettled([old])
  expect(pageStatus.value).toBe('')
  beginPageLoad()
  await expect(trackPageRead(() => Promise.reject(new Error()))).rejects.toThrow()
  expect(pageStatus.value).toBe('failed')
  beginPageLoad()
  expect(pageStatus.value).toBe('')
})

it('로그인 전 401은 연결 실패가 아니다', async () => {
  beginPageLoad()
  await trackPageRead(() => Promise.reject({ status: 401 })).catch(() => {})
  expect(pageStatus.value).toBe('')
})

it('최신 탭에서 검색으로 이동하면 먼저 시작한 피드 응답이 검색 표시를 끄지 않는다', async () => {
  const feed = Promise.withResolvers()
  const search = Promise.withResolvers()
  beginPageLoad()
  const first = trackPageRead(() => feed.promise)
  vi.advanceTimersByTime(300)
  expect(pageStatus.value).toBe('loading')
  beginPageLoad()
  const second = trackPageRead(() => search.promise)
  expect(pageStatus.value).toBe('')
  vi.advanceTimersByTime(300)
  feed.resolve()
  await first
  expect(pageStatus.value).toBe('loading')
  search.resolve()
  await second
  expect(pageStatus.value).toBe('')
})

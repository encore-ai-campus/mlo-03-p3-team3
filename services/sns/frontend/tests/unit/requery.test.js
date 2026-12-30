import { effectScope, nextTick, ref } from 'vue'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { confirmedEmpty, useRequeries } from '../../src/views/search/requery'
import { search } from '../../src/stores/session'

vi.mock('../../src/stores/session', () => ({ search: vi.fn() }))

let scope
let phrase
const flush = () => vi.advanceTimersByTimeAsync(0)
const result = items => ({ ok: true, json: async () => ({ items }) })

beforeEach(() => {
  vi.useFakeTimers()
  scope = effectScope()
  phrase = ref('우유')
})

afterEach(() => {
  scope.stop()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

it('후보만 조회하고 하나를 선택한 뒤에는 중복 제출하지 않는다', async () => {
  const request = vi.fn(async () => result(['두유', '두유', '우유', '커피', null]))
  vi.stubGlobal('fetch', request)
  const { items, select } = scope.run(() => useRequeries(phrase))
  expect(items.value).toEqual([])
  select('두유')
  await flush()
  expect(items.value).toEqual(['두유', '커피'])
  expect(request).toHaveBeenCalledOnce()
  const [url, options] = request.mock.calls[0]
  expect(url).toBe('/api/search/reformulations')
  expect(options.headers).toEqual({ 'X-Search-Prefix': encodeURIComponent('우유') })
  expect(options.cache).toBe('no-store')
  select('목록 외')
  expect(search).not.toHaveBeenCalled()
  select('두유')
  select('커피')
  expect(search).toHaveBeenCalledOnce()
  expect(search).toHaveBeenCalledWith('두유')
})

it('조건 전환 중 뒤늦게 온 자료를 버리고 화면을 떠나면 취소한다', async () => {
  const queue = []
  vi.stubGlobal('fetch', vi.fn(() => new Promise(resolve => queue.push(resolve))))
  const { items } = scope.run(() => useRequeries(phrase))
  phrase.value = '사과'
  await nextTick()
  queue[1](result(['과일']))
  await flush()
  queue[0](result(['우유빙수']))
  await flush()
  expect(items.value).toEqual(['과일'])
  phrase.value = '딸기'
  await nextTick()
  expect(items.value).toEqual([])
  scope.stop()
  expect(fetch.mock.calls[2][1].signal.aborted).toBe(true)
  queue[2](result(['과일']))
  await flush()
  expect(items.value).toEqual([])
})

it('후보 서비스 장애와 잘못된 응답은 빈 목록으로 처리한다', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce({ ok: false, status: 503, json: async () => null })
    .mockResolvedValueOnce(result(null)))
  const { items } = scope.run(() => useRequeries(phrase))
  await flush()
  expect(items.value).toEqual([])
  phrase.value = '사과'
  await flush()
  expect(items.value).toEqual([])
  expect(search).not.toHaveBeenCalled()
})

it('집계가 비어 있거나 검색 건수가 확인되지 않으면 후보를 표시하지 않는다', async () => {
  expect(confirmedEmpty({ counts: { posts: 0, users: 0, tags: 0 } }, 'all')).toBe(true)
  expect(confirmedEmpty({ counts: { posts: 0, users: null, tags: null } }, 'posts')).toBe(true)
  expect(confirmedEmpty({ counts: { posts: 0, users: null, tags: null } }, 'all')).toBe(false)
  expect(confirmedEmpty({ counts: { posts: 0, users: 0, tags: 1 } }, 'all')).toBe(false)
  expect(confirmedEmpty({}, 'all')).toBe(false)
  vi.stubGlobal('fetch', vi.fn(async () => result([])))
  const { items, select } = scope.run(() => useRequeries(phrase))
  await flush()
  expect(items.value).toEqual([])
  select('카페')
  expect(search).not.toHaveBeenCalled()
})

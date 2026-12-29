import { effectScope } from 'vue'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { discovery } from '../../src/api/user'
import { useAutocomplete } from '../../src/views/search/autocomplete'

let scope
let menu
const pause = () => vi.advanceTimersByTimeAsync(250)

beforeEach(() => {
  vi.useFakeTimers()
  scope = effectScope()
  menu = scope.run(useAutocomplete)
})

afterEach(() => {
  scope.stop()
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('한글 조합 중과 공백에는 조회하지 않고 연속 입력은 마지막 값만 조회한다', async () => {
  const request = vi.spyOn(discovery, 'autocomplete').mockResolvedValue({ items: ['커피'] })
  menu.update('ㅋ', true)
  await pause()
  menu.update('커')
  menu.update('커ㅍ', true)
  await pause()
  menu.update('  ')
  await pause()
  expect(request).not.toHaveBeenCalled()
  menu.update('커')
  menu.update(' 커피 ')
  await pause()
  expect(request).toHaveBeenCalledOnce()
  expect(request.mock.calls[0][0]).toBe('커피')
  expect(menu.items.value).toEqual(['커피'])
})

it('취소를 무시하고 늦게 온 응답은 새 후보나 빈 입력을 덮지 않는다', async () => {
  const pending = []
  const request = vi.spyOn(discovery, 'autocomplete').mockImplementation(
    () => new Promise(resolve => pending.push(resolve)),
  )
  menu.update('a')
  await pause()
  menu.update('ab')
  expect(request.mock.calls[0][1].aborted).toBe(true)
  await pause()
  pending[1]({ items: ['abc'] })
  await pause()
  pending[0]({ items: ['aaa'] })
  await pause()
  expect(menu.items.value).toEqual(['abc'])
  menu.update('abc')
  expect(menu.items.value).toEqual([])
  await pause()
  menu.update('')
  pending[2]({ items: ['abcd'] })
  await pause()
  expect(menu.items.value).toEqual([])
})

it('후보를 순환하고 새 입력·취소·오류에서 선택을 비운다', async () => {
  const request = vi.spyOn(discovery, 'autocomplete').mockResolvedValue({ items: ['a', 'ab'] })
  menu.update('a')
  await pause()
  menu.move(-1)
  expect(menu.active.value).toBe(1)
  menu.move(1)
  expect(menu.active.value).toBe(0)
  request.mockRejectedValueOnce(new Error('503'))
  menu.update('ab')
  await pause()
  expect(menu.active.value).toBe(-1)
  expect(menu.items.value).toEqual([])
  menu.update('abc')
  menu.cancel()
  await pause()
  expect(request).toHaveBeenCalledTimes(2)
  menu.update('abcd')
  await pause()
  scope.stop()
  expect(request.mock.calls[2][1].aborted).toBe(true)
})

it('잘못된 응답은 후보가 없는 상태로 처리한다', async () => {
  vi.spyOn(discovery, 'autocomplete').mockResolvedValue({ items: null })
  menu.update('커')
  await pause()
  expect(menu.items.value).toEqual([])
})

it('검색 문맥 없이 별도 경로로 접두어를 인코딩해 보낸다', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ items: [] }) })))
  menu.update('한 글 %_&+')
  await pause()
  const [path, options] = fetch.mock.calls[0]
  const url = new URL(path, 'http://localhost')
  expect(url.pathname).toBe('/api/search/autocomplete')
  expect(url.search).toBe('')
  expect(options.headers).toEqual({ 'X-Search-Prefix': encodeURIComponent('한 글 %_&+') })
  expect(options.cache).toBe('no-store')
})

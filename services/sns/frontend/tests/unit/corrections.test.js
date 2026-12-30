import { effectScope, ref } from 'vue'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { useCorrection } from '../../src/views/search/corrections'
import { search } from '../../src/stores/session'

vi.mock('../../src/stores/session', () => ({ search: vi.fn() }))
const candidate = { word: '겨울 캠핑', kind: 'spacing' }
const reply = () => Response.json({ items: [candidate] })
const request = vi.fn()
let scope, phrase, other
const start = () => scope.run(() => useCorrection(phrase, other))

beforeEach(() => {
  scope = effectScope()
  phrase = ref('겨울캠핑')
  other = ref([])
  vi.stubGlobal('fetch', request)
})
afterEach(() => {
  scope.stop()
  vi.resetAllMocks()
  vi.unstubAllGlobals()
})

it('사전 제안과 행동 기반 후보의 중복을 숨기고 선택해야만 재검색한다', async () => {
  request.mockImplementation(async () => reply())
  const menu = start()
  await vi.waitFor(() => expect(menu.candidate.value).toEqual(candidate))
  expect(phrase.value).toBe('겨울캠핑')
  expect(request.mock.calls[0][0]).toBe('/api/search/corrections')
  expect(request.mock.calls[0][1].headers['X-Search-Prefix']).toBe(encodeURIComponent(phrase.value))
  other.value = [' 겨울   캠핑 ']
  expect(menu.candidate.value).toBeNull()
  await menu.select()
  expect(search).not.toHaveBeenCalled()
  other.value = []
  await Promise.all([menu.select(), menu.select()])
  expect(search).toHaveBeenCalledExactlyOnceWith('겨울 캠핑')
})

it('표시 후 철회한 후보를 다시 검색하지 않는다', async () => {
  request.mockResolvedValueOnce(reply()).mockResolvedValueOnce(Response.json({ items: [] }))
  const menu = start()
  await vi.waitFor(() => expect(menu.candidate.value).toEqual(candidate))
  await menu.select()
  expect(menu.candidate.value).toBeNull()
  expect(search).not.toHaveBeenCalled()
})

it('입력이 바뀌면 이전 응답을 버리고 새 조회가 실패해도 검색을 시작하지 않는다', async () => {
  let resolve
  request.mockImplementationOnce(() => new Promise(done => { resolve = done }))
    .mockRejectedValueOnce(new Error('장애'))
  const menu = start()
  phrase.value = '정상 단어'
  await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(2))
  expect(request.mock.calls[0][1].signal.aborted).toBe(true)
  resolve(reply())
  await new Promise(done => setTimeout(done))
  expect(menu.candidate.value).toBeNull()
  expect(search).not.toHaveBeenCalled()
})

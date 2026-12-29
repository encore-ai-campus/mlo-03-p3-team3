import { afterEach, beforeEach, expect, it, vi } from 'vitest'

beforeEach(() => vi.resetModules())
afterEach(() => vi.unstubAllGlobals())

const answer = status => vi.fn(async () => ({ ok: false, status, json: async () => ({ detail: '로그인이 필요합니다.' }) }))

it('연결이 끊기면 브라우저의 영어 문구 대신 한국어로 알린다', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch') }))
  const { api } = await import('../../src/api/session')
  await expect(api('chat/rooms')).rejects.toThrow('연결하지 못했어요. 인터넷 연결을 확인해 주세요.')
})

it('조회가 15초를 넘으면 끊고 연결 실패로 알린다', async () => {
  const timeout = vi.spyOn(AbortSignal, 'timeout').mockReturnValue(AbortSignal.abort(new DOMException('', 'TimeoutError')))
  vi.stubGlobal('fetch', vi.fn(async (url, { signal }) => signal.throwIfAborted()))
  const { api } = await import('../../src/api/session')
  await expect(api('feed')).rejects.toThrow('연결하지 못했어요.')
  expect(timeout).toHaveBeenCalledWith(15000)
  timeout.mockRestore()
})

it('화면이 스스로 취소한 조회는 연결 실패로 바꾸지 않는다', async () => {
  vi.stubGlobal('fetch', vi.fn(async (url, { signal }) => signal.throwIfAborted()))
  const { api } = await import('../../src/api/session')
  await expect(api('feed', { signal: AbortSignal.abort() })).rejects.toMatchObject({ name: 'AbortError' })
})

it('로그인 확인이 연결 문제로 실패하면 로그아웃과 구분한다', async () => {
  vi.stubGlobal('fetch', answer(503))
  const { loadSession, session } = await import('../../src/stores/session')
  await loadSession()
  expect(session).toMatchObject({ ready: true, user: null, offline: true })
  vi.stubGlobal('fetch', answer(401))
  await loadSession()
  expect(session).toMatchObject({ ready: true, user: null, offline: false })
})

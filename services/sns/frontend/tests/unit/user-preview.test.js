import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'

let demo

beforeEach(async () => {
  vi.resetModules()
  vi.stubGlobal('sessionStorage', { getItem: vi.fn(() => null), setItem: vi.fn() })
  demo = await import('../../src/stores/demo')
})

afterEach(async () => {
  await nextTick()
  vi.unstubAllGlobals()
})

it('빈 목록과 저장 데이터 오류를 구분하고 다시 불러온다', () => {
  sessionStorage.getItem.mockReturnValueOnce('{')
  demo.restorePreview()
  expect(demo.loadStatus.error).toBe(true)
  sessionStorage.getItem.mockReturnValueOnce(JSON.stringify({ ...demo.state, posts: [] }))
  demo.restorePreview()
  expect(demo.loadStatus.error).toBe(false)
  expect(demo.state.posts).toHaveLength(0)
})

it('가입한 사용자는 같은 탭에서 로그인하고 중복 가입은 거절된다', async () => {
  const data = {
    email: 'user@example.org',
    handle: 'user_01',
    nickname: '사용자',
    password: crypto.randomUUID(),
  }
  await demo.signup(data)
  await expect(demo.login(data)).resolves.toBe(data.handle)
  await expect(demo.signup(data)).rejects.toThrow('이미 사용 중')
  await expect(demo.login({ ...data, password: crypto.randomUUID() })).rejects.toThrow('비밀번호')
  expect(JSON.stringify(demo.state)).not.toContain(data.password)
})

it('차단한 계정의 게시물과 대화를 숨기고 팔로우를 해제한다', () => {
  demo.state.current = 'jimin_tmi'
  const other = demo.account('harin_night')
  const conversation = () => demo.inbox.value.filter(item =>
    item.sender === other.handle || item.recipient === other.handle)
  expect(conversation().length).toBeGreaterThan(0)
  demo.block(other)
  expect(demo.me.value.following).not.toContain(other.handle)
  expect(demo.posts.value.some(post => post.author === other.handle)).toBe(false)
  expect(conversation()).toHaveLength(0)
  expect(demo.inbox.value.length).toBeGreaterThan(0)
})

it('다른 시연 계정의 대화는 메시지 화면에 표시하지 않는다', () => {
  demo.state.current = 'taeo_map'
  expect(demo.inbox.value).toHaveLength(0)
})

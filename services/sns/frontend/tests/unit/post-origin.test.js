import { afterEach, beforeEach, expect, it, vi } from 'vitest'

// 브라우저 방문 기록을 흉내 낸다. 새 주소로 가면 state가 비고, 뒤로 가면 남겨 둔 state가 돌아온다.
let entries, index, nav
const current = () => entries[index]
async function open(hash, state = null) {
  entries = [{ hash, state }]
  index = 0
  vi.resetModules()
  vi.stubGlobal('location', { get hash() { return current().hash } })
  vi.stubGlobal('history', {
    get state() { return current().state },
    replaceState(state) { current().state = state },
  })
  nav = await import('../../src/stores/postOrigin')
}
function go(hash) {
  const before = current().hash
  entries = [...entries.slice(0, index + 1), { hash, state: null }]
  index += 1
  nav.trackRoute(before, hash)
}
function back() {
  const before = current().hash
  index -= 1
  nav.trackRoute(before, current().hash)
}
beforeEach(() => open('#/home'))
afterEach(() => vi.unstubAllGlobals())

it('게시물을 닫으면 열기 전 화면으로 돌아간다', () => {
  for (const from of ['#/search', '#/search/%EC%A0%90%EC%8B%AC', '#/profile/minsu', '#/messages/room-3', '#/home']) {
    go(from)
    go('#/post/1')
    expect(nav.postOrigin()).toBe(from)
    go(nav.postOrigin())
    expect(nav.cameBack()).toBe(true)
  }
})

it('주소 없이 연 첫 화면은 홈으로 본다', async () => {
  await open('')
  go('#/post/1')
  expect(nav.postOrigin()).toBe('#/home')
})

it('게시물을 연 채 새로고침해도 열기 전 화면을 기억한다', async () => {
  go('#/search')
  go('#/post/1')
  await open('#/post/1', current().state)
  expect(nav.postOrigin()).toBe('#/search')
})

it('주소로 바로 들어온 게시물은 홈으로 돌아간다', async () => {
  await open('#/post/1')
  expect(nav.postOrigin()).toBe('#/home')
  go('#/profile/minsu')
  back()
  expect(nav.postOrigin()).toBe('#/home')
})

it('작성자 프로필에 갔다가 뒤로 와도 처음 열었던 화면을 유지한다', () => {
  go('#/search')
  go('#/post/1')
  go('#/profile/minsu')
  expect(nav.cameBack()).toBe(false)
  go('#/post/2')
  expect(nav.postOrigin()).toBe('#/profile/minsu')
  back()
  expect(nav.cameBack()).toBe(true)
  back()
  expect(nav.postOrigin()).toBe('#/search')
})

it('글쓰기·수정 화면으로는 돌아가지 않는다', () => {
  go('#/search')
  go('#/create')
  go('#/post/1')
  expect(nav.postOrigin()).toBe('#/home')
  go('#/search')
  go('#/post/1')
  go('#/edit/1')
  go('#/post/1')
  expect(nav.postOrigin()).toBe('#/search')
  go('#/profile/me')
  go('#/edit/2')
  go('#/post/2')
  expect(nav.postOrigin()).toBe('#/profile/me')
})

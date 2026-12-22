import { beforeEach, expect, it, vi } from 'vitest'

let list
beforeEach(async () => {
  vi.resetModules()
  list = await import('../../src/views/feed/list')
})

it('이어 붙일 때 겹친 글·사용자를 한 번만 남긴다', () => {
  expect(list.appendNew([{ id: 3 }, { id: 2 }], [{ id: 2 }, { id: 1 }])).toEqual([{ id: 3 }, { id: 2 }, { id: 1 }])
  expect(list.appendNew([{ handle: 'a' }], [{ handle: 'a' }, { handle: 'b' }])).toHaveLength(2)
})

it('개수가 상한을 넘으면 +를 붙이고 세지 않은 범위는 0으로 본다', () => {
  const result = { counts: { posts: 100, users: 3, tags: null }, counts_capped: ['posts'] }
  expect(list.countLabel(result, 'all')).toBe('103+')
  expect(list.countLabel(result, 'users')).toBe('3')
  expect(list.countLabel(null, 'all')).toBe('0')
})

it('글이나 알림 창에서 돌아올 때만 목록을 되살린다', () => {
  const state = { tab: '추천', list: [{ id: 1 }], owner: 'a' }
  list.enterPage('home', 'a')
  list.rememberFeed('home', state)
  list.enterPage('post', 'a')
  expect(list.enterPage('home', 'a')).toMatchObject({ tab: '추천' })
  list.rememberFeed('home', state)
  expect(list.enterPage('home', 'a')).toMatchObject({ tab: '추천' })
  list.rememberFeed('home', state)
  list.enterPage('explore', 'a')
  expect(list.enterPage('home', 'a')).toBeNull()
})

it('다른 계정으로 바꾸면 이전 계정의 목록을 쓰지 않는다', () => {
  list.enterPage('home', 'a')
  list.rememberFeed('home', { list: [{ id: 1 }], owner: 'a' })
  expect(list.enterPage('home', 'b')).toBeNull()
})

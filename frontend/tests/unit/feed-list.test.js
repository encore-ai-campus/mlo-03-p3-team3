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

it('광고를 받은 쪽의 다섯 번째 칸, 네 번째 글 바로 뒤에 둔다', () => {
  const items = [11, 12, 13, 14, 15].map(id => ({ id }))
  const ads = [{ slot_index: 5, impression_token: 't' }]
  expect(list.placeAds([], { items, ads })).toEqual([{ slot_index: 5, impression_token: 't', after: 14 }])
  // 이미 있던 글 뒤라면 읽고 지나온 자리에 끼어들게 되므로 넣지 않는다.
  expect(list.placeAds([{ id: 14 }], { items, ads })).toEqual([])
  expect(list.placeAds([], { items: items.slice(0, 2), ads })).toEqual([])
  expect(list.placeAds([], { items })).toEqual([])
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

it('프로필·검색 결과 목록은 한 번 꺼내면 지우고 오래되면 쓰지 않는다', () => {
  vi.useFakeTimers()
  try {
    list.rememberFeed('profile/minsu', { list: [{ id: 1 }], owner: 'a' })
    expect(list.recall('profile/minsu', 'a')).toMatchObject({ list: [{ id: 1 }] })
    expect(list.recall('profile/minsu', 'a')).toBeNull()
    list.rememberFeed('profile/minsu', { list: [{ id: 1 }], owner: 'a' })
    vi.advanceTimersByTime(11 * 60 * 1000)
    expect(list.recall('profile/minsu', 'a')).toBeNull()
  } finally {
    vi.useRealTimers()
  }
})

it('상세에서 지운 글은 되살린 목록에서 빼고, 검색 결과는 다시 찾게 한다', () => {
  list.rememberFeed('profile/a', { list: [{ id: 1 }, { id: 2 }], owner: 'a' })
  list.rememberFeed('search/점심', { list: [], result: { items: [{ id: 1 }] }, owner: 'a' })
  list.forgetPost(1)
  expect(list.recall('profile/a', 'a').list).toEqual([{ id: 2 }])
  expect(list.recall('search/점심', 'a')).toBeNull()
})

it('차단하면 보관한 목록을 모두 버린다', () => {
  list.rememberFeed('home', { list: [{ id: 1 }], owner: 'a' })
  list.forgetFeeds()
  expect(list.recall('home', 'a')).toBeNull()
})

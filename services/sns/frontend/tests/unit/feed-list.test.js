import { beforeEach, expect, it, vi } from 'vitest'
import { reactive } from 'vue'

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

it('광고를 서버가 정한 칸 바로 앞 글 뒤에 놓고, 그 글이 이미 있으면 뺀다', () => {
  const page = { items: [1, 2, 3, 4, 5].map(id => ({ id })), ads: [{ slot_index: 5, creative: { id: 9 } }] }
  expect(list.placeAds([], page)).toEqual([{ slot_index: 5, creative: { id: 9 }, after: 4 }])
  expect(list.placeAds([{ id: 4 }], page)).toEqual([])
  const long = { items: Array.from({ length: 20 }, (_, n) => ({ id: n + 1 })), ads: [{ slot_index: 5 }, { slot_index: 15 }] }
  expect(list.placeAds([], long).map(ad => ad.after)).toEqual([4, 14])
  expect(list.placeAds([], { items: [{ id: 1 }] })).toEqual([])
})

it('광고를 누르면 게시물·프로필·광고주가 등록한 주소로 연결하고 등록한 주소만 새 탭으로 연다', () => {
  expect(list.adLink({ type: 'post', handle: 'cafe', post_id: 7 })).toEqual({ href: '#/post/7', label: '게시물 보기' })
  expect(list.adLink({ type: 'profile', handle: 'cafe' })).toEqual({ href: '#/profile/cafe', label: '프로필 보기' })
  expect(list.adLink({ type: 'url', handle: 'cafe', url: 'https://cafe.example/a' })).toEqual({
    href: 'https://cafe.example/a', label: '자세히 보기', target: '_blank', rel: 'noopener noreferrer',
  })
  const label = link_type => list.adLink({ type: 'url', handle: 'cafe', url: 'https://cafe.example/a', link_type }).label
  expect(['site', 'shop', 'recruit', 'event', '모르는 값'].map(label)).toEqual(['자세히 보기', '구매하러 가기', '지원하기', '신청하기', '자세히 보기'])
})

it('가상 상품이나 짱구 광고도 시연 화면이 아니라 등록한 주소로 연결한다', () => {
  const registered = { href: 'https://shop.example/item', label: '구매하러 가기', target: '_blank', rel: 'noopener noreferrer' }
  expect(list.adLink({ type: 'url', handle: 'ongyeol_knit', url: 'https://shop.example/item', link_type: 'shop' })).toEqual(registered)
  expect(list.adLink({ type: 'url', handle: 'eaos', url: 'https://shop.example/item', link_type: 'shop' })).toEqual(registered)
})

it('추천 글에는 가장 관심 있는 태그 하나만 보여 준다', () => {
  const interests = [{ name: '커피' }, { name: '산책' }]
  expect(list.interestOf({ tags: ['산책', '커피'] }, interests)).toBe('커피')
  expect(list.interestOf({ tags: ['서울'] }, interests)).toBe('')
  expect(list.interestOf({}, interests)).toBe('')
})

it('상세에서 바뀐 반응을 보관한 목록의 같은 글에 적고, 바뀌지 않은 값은 건드리지 않는다', () => {
  const copy = id => ({ id, liked_by_me: false, like_count: 0, comment_count: 0, excerpt: '앞부분' })
  const [home, other, ad, found] = [copy(1), copy(2), copy(1), copy(1)]
  list.rememberFeed('home', { list: [home, other], ads: [{ post: ad }, { post: null }], owner: 'a' })
  list.rememberFeed('search/점심', { list: [], result: { sections: { posts: [found] } }, owner: 'a' })
  const detail = reactive({ ...copy(1), like_count: 7, content: '전체 본문' })
  list.shareReactions(detail)
  expect(home).toMatchObject({ like_count: 7, excerpt: '앞부분' })
  expect(home.content).toBeUndefined()
  // 상세를 닫아 목록이 화면으로 돌아간 뒤에 온 결과도 적는다.
  list.recall('home', 'a')
  home.liked_by_me = true
  detail.comment_count = 1
  for (const item of [home, ad, found]) expect(item.comment_count).toBe(1)
  expect(home.liked_by_me).toBe(true)
  expect(other).toEqual(copy(2))
})

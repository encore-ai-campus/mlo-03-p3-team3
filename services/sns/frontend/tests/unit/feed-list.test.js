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

it('게시물·프로필 광고는 내부로 연결하고 URL 광고는 시연 화면으로 보낸다', () => {
  expect(list.adLink({ type: 'post', handle: 'cafe', post_id: 7 })).toEqual({ href: '#/post/7', label: '게시물 보기' })
  expect(list.adLink({ type: 'profile', handle: 'cafe' })).toEqual({ href: '#/profile/cafe', label: '프로필 보기' })
  expect(list.adLink({ type: 'url', handle: 'cafe', url: 'https://cafe.example/a' })).toEqual({
    href: '/TMI-ad-preview.html?demo-ad=all', label: '시연용 가상 광고', demo: true,
  })
  const label = link_type => list.adLink({ type: 'url', handle: 'cafe', url: 'https://cafe.example/a', link_type }).label
  expect(['site', 'shop', 'recruit', 'event', '모르는 값'].map(label)).toEqual(Array(5).fill('시연용 가상 광고'))
})

it('짱구 광고는 해당 계정과 제목만 전용 상세로 연결하고 외부 이미지는 전달하지 않는다', () => {
  const landing = { type: 'url', handle: 'eaos' }
  const title = '짱구는 못말려'
  const image = '/media/posts/2026/12/pending/abc123_t480.webp'
  expect(list.adLink(landing, title, image).href).toBe('/?demo-ad=eaos#image=' + encodeURIComponent(image))
  expect(list.adLink(landing, title, 'https://example.org/a.webp').href).toBe('/?demo-ad=eaos')
  expect(list.adLink(landing, '다른 광고').href).toBe('/TMI-ad-preview.html?demo-ad=all')
  expect(list.adLink({ ...landing, handle: 'other' }, title).href).toBe('/TMI-ad-preview.html?demo-ad=all')
})

it('등록된 URL 광고는 대응하는 TMI 미리보기 페이지로 연결한다', () => {
  const landing = { type: 'url', handle: 'ongyeol_knit', url: 'https://shop.example/item' }
  const title = '목이 편한 하프넥 니트'
  const link = list.adLink(landing, title)
  const catalog = '/TMI-ad-preview.html?demo-ad=all'
  expect(list.adLink(landing, '다른 상품').href).toBe(catalog)
  expect(list.adLink(landing).href).toBe(catalog)
  expect(list.adLink({ ...landing, handle: 'harukan_note' }, title).href).toBe(catalog)
  expect(link.href).toBe('/TMI-ad-preview.html?demo-ad=ongyeol_knit')
  expect(link.demo).toBe(true)
})

it('추천 글에는 가장 관심 있는 태그 하나만 보여 준다', () => {
  const interests = [{ name: '커피' }, { name: '산책' }]
  expect(list.interestOf({ tags: ['산책', '커피'] }, interests)).toBe('커피')
  expect(list.interestOf({ tags: ['서울'] }, interests)).toBe('')
  expect(list.interestOf({}, interests)).toBe('')
})

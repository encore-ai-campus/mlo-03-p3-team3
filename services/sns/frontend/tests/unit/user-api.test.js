import { afterEach, beforeEach, expect, it, vi } from 'vitest'

let calls

beforeEach(() => {
  vi.resetModules()
  calls = []
  vi.stubGlobal('fetch', vi.fn(async (url, options) => {
    calls.push({ url, method: options.method, body: options.body })
    return { ok: true, status: 200, json: async () => ({ items: [], next_cursor: null, unread_count: 0 }) }
  }))
  const store = new Map()
  vi.stubGlobal('localStorage', { getItem: key => store.get(key) ?? null, setItem: (key, value) => store.set(key, value) })
  vi.stubGlobal('location', { hash: '', protocol: 'https:', host: 'tmi.example' })
})

afterEach(() => vi.unstubAllGlobals())

it('쿼리에서 빈 값을 빼고 handle·태그를 인코딩한다', async () => {
  const { posts, discovery } = await import('../../src/api/user')
  await posts.feed('latest')
  await posts.byTag('야간 버스', 'abc')
  await discovery.search('점심', 'users')
  expect(calls.map(call => call.url)).toEqual([
    '/api/feed?tab=latest',
    '/api/tags/%EC%95%BC%EA%B0%84%20%EB%B2%84%EC%8A%A4/posts?cursor=abc',
    '/api/search?q=%EC%A0%90%EC%8B%AC&scope=users',
  ])
})

it('좋아요·북마크는 켜면 PUT, 끄면 DELETE를 보낸다', async () => {
  const { posts } = await import('../../src/api/user')
  await posts.like(3, true)
  await posts.bookmark(3, false)
  expect(calls.map(call => [call.method, call.url])).toEqual([
    ['PUT', '/api/posts/3/like'],
    ['DELETE', '/api/posts/3/bookmark'],
  ])
})

it('반응에는 보고 있던 노출의 번호를 함께 보내고, 취소에는 보내지 않는다', async () => {
  const { posts } = await import('../../src/api/user')
  await posts.like(3, true, 'i-1')
  await posts.like(3, false, 'i-1')
  await posts.comment(3, '안녕', undefined, 'i-1')
  await posts.comment(3, '안녕', 9)
  expect(calls.map(call => call.body && JSON.parse(call.body))).toEqual([
    { impression_id: 'i-1' },
    undefined,
    { content: '안녕', impression_id: 'i-1' },
    { content: '안녕', reply_to_id: 9 },
  ])
})

it('채팅 소켓 주소는 https에서 wss를 쓴다', async () => {
  const { chat } = await import('../../src/api/user')
  expect(chat.socketUrl(7)).toBe('wss://tmi.example/api/ws/rooms/7')
})

it('채팅 수정과 삭제는 방과 메시지 번호를 사용한다', async () => {
  const { chat } = await import('../../src/api/user')
  await chat.editMessage(7, 12, '수정')
  await chat.deleteMessage(7, 12)
  await chat.deleteRoom(7)
  expect(calls).toEqual([
    { url: '/api/rooms/7/messages/12', method: 'PATCH', body: JSON.stringify({ body: '수정' }) },
    { url: '/api/rooms/7/messages/12', method: 'DELETE', body: undefined },
    { url: '/api/rooms/7', method: 'DELETE', body: undefined },
  ])
})

it('채팅 첨부는 파일과 설명, 요청 번호를 multipart로 보낸다', async () => {
  const { chat } = await import('../../src/api/user')
  const file = new File(['video'], 'clip.mp4', { type: 'video/mp4' })
  await chat.sendAttachment(7, file, '설명', 'req-1')
  const [call] = calls
  expect(call.url).toBe('/api/rooms/7/messages/attachment')
  expect(call.method).toBe('POST')
  expect(call.body.get('file')).toBe(file)
  expect(call.body.get('body')).toBe('설명')
  expect(call.body.get('client_request_id')).toBe('req-1')
  expect(chat.attachmentUrl(7, 12)).toBe('/api/rooms/7/messages/12/attachment')
})

it('메시지 공감은 같은 주소에서 선택하거나 취소한다', async () => {
  const { chat } = await import('../../src/api/user')
  await chat.setReaction(7, 12, 'heart')
  await chat.clearReaction(7, 12)
  expect(calls).toEqual([
    { url: '/api/rooms/7/messages/12/reaction', method: 'PUT', body: '{"reaction":"heart"}' },
    { url: '/api/rooms/7/messages/12/reaction', method: 'DELETE', body: undefined },
  ])
})

it('최근 검색은 중복 없이 최신순 8개만 이 브라우저에 남긴다', async () => {
  const { search, recentSearches, session } = await import('../../src/stores/session')
  // 최근 검색은 로그인한 계정별로 저장한다.
  session.user = { handle: 'tester' }
  for (let n = 0; n < 10; n++) search('검색어' + n)
  search('검색어5')
  const list = recentSearches()
  expect(list).toHaveLength(8)
  expect(list[0]).toBe('검색어5')
  expect(new Set(list).size).toBe(8)
  expect(location.hash).toBe('/search/' + encodeURIComponent('검색어5'))
})

it('상대 시간을 짧게 보여 준다', async () => {
  const { timeAgo } = await import('../../src/api/user')
  expect(timeAgo(new Date().toISOString())).toBe('방금')
  expect(timeAgo(new Date(Date.now() - 5 * 60000).toISOString())).toBe('5분')
  expect(timeAgo(new Date(Date.now() - 3 * 3600000).toISOString())).toBe('3시간')
})

it('광고를 그리는 화면만 광고를 받고, 숨기기는 PUT, 되돌리기는 DELETE를 보낸다', async () => {
  const { posts, ads } = await import('../../src/api/user')
  await posts.feed('latest', undefined, false)
  await posts.feed('latest', 'abc', true)
  await ads.hide(3, true)
  await ads.hide(3, false)
  await ads.why('a.b')
  expect(calls.map(call => [call.method, call.url]).slice(0, 5)).toEqual([
    [calls[0].method, '/api/feed?tab=latest'], [calls[1].method, '/api/feed?tab=latest&cursor=abc&ads=true'],
    ['PUT', '/api/ads/3/hide'], ['DELETE', '/api/ads/3/hide'], [calls[4].method, '/api/ads/why?token=a.b'],
  ])
})

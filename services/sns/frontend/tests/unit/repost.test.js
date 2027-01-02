import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'

let calls, broken

beforeEach(() => {
  vi.resetModules()
  calls = []
  broken = false
  vi.stubGlobal('fetch', vi.fn(async (url, options = {}) => {
    calls.push([options.method || 'GET', url])
    if (broken) return { ok: false, status: 503, json: async () => ({ detail: '잠시 후 다시 시도해 주세요.' }) }
    return { ok: true, status: 200, json: async () => ({ items: [], next_cursor: null }) }
  }))
  vi.stubGlobal('localStorage', { getItem: () => null, setItem() {} })
  vi.stubGlobal('location', { hash: '', protocol: 'https:', host: 'tmi.example' })
  vi.stubGlobal('history', { state: null, replaceState() {} })
})
afterEach(() => vi.unstubAllGlobals())

const post = more => ({
  id: 3, title: '제목', excerpt: '본문', author: { handle: 'writer', nickname: '글쓴이', avatar_url: null }, tags: [],
  like_count: 0, comment_count: 0, repost_count: 4, reposted_by_me: false, status: 'active', is_edited: false,
  created_at: '2027-01-01T00:00:00Z', updated_at: '2027-01-01T00:00:00Z', ...more,
})

// 화면을 한 번 그린 HTML과, 버튼이 부르는 함수와 값을 함께 돌려준다.
async function open(load, props) {
  const { session } = await import('../../src/stores/session')
  session.user = { handle: 'me', nickname: '나', avatar_url: null }
  const view = (await load()).default
  let state
  const html = await renderToString(createSSRApp({ ...view, setup: (given, context) => (state = view.setup(given, context)) }, props))
  return { html, state }
}
const card = more => open(() => import('../../src/components/common/PostCard.vue'), { post: post(more), surface: 'home_recommended' })
const button = html => html.match(/<button[^>]*aria-label="리포스트"[^>]*>/)?.[0]

it('누르면 바로 하나 늘고, 다시 누르면 취소한다', async () => {
  const { html, state } = await card()
  expect(button(html)).toContain('aria-pressed="false"')
  expect(html).toContain('aria-label="리포스트 4개"')
  const sending = state.repost()
  expect([state.item.value.reposted_by_me, state.item.value.repost_count]).toEqual([true, 5])
  await sending
  await state.repost()
  expect([state.item.value.reposted_by_me, state.item.value.repost_count]).toEqual([false, 4])
  expect(calls).toEqual([['PUT', '/api/posts/3/repost'], ['DELETE', '/api/posts/3/repost']])
})

it('서버가 실패하면 누르기와 취소 모두 전으로 되돌린다', async () => {
  broken = true
  for (const before of [false, true]) {
    const { state } = await card({ reposted_by_me: before })
    await state.repost()
    expect([state.item.value.reposted_by_me, state.item.value.repost_count]).toEqual([before, 4])
    expect(state.error.value).toBe('잠시 후 다시 시도해 주세요.')
  }
})

it('누를 때만 한 바퀴 돌고, 처음 열 때와 취소하거나 되돌아올 때는 돌지 않는다', async () => {
  const { html, state } = await card({ reposted_by_me: true })
  expect(html).toContain('class="repost-icon on"')
  expect(html).toContain('rotate(0deg)')
  await state.repost()
  expect(state.turns.value).toBe(0)
  await state.repost()
  expect(state.turns.value).toBe(1)
  broken = true
  await state.repost()
  expect([state.item.value.reposted_by_me, state.turns.value]).toEqual([true, 1])
})

it('빠르게 여러 번 눌러도 요청은 하나씩 보내고 마지막에 누른 상태로 끝난다', async () => {
  const { state } = await card()
  const first = state.repost()
  state.repost()
  expect([state.item.value.reposted_by_me, state.item.value.repost_count]).toEqual([false, 4])
  expect(calls.length).toBe(1)
  await first
  expect(calls.map(call => call[0])).toEqual(['PUT', 'DELETE'])
  const again = state.repost()
  state.repost()
  state.repost()
  await again
  expect([state.item.value.reposted_by_me, state.item.value.repost_count]).toEqual([true, 5])
  expect(calls.map(call => call[0])).toEqual(['PUT', 'DELETE', 'PUT'])
})

it('0이거나 값이 없으면 숫자를 숨기고, 값이 없어도 1부터 센다', async () => {
  expect((await card({ repost_count: 0 })).html).not.toMatch(/리포스트 \d+개/)
  const { html, state } = await card({ repost_count: undefined })
  expect(html).not.toMatch(/리포스트 \d+개/)
  expect(button(html)).toContain('aria-pressed="false"')
  await state.repost()
  expect(state.item.value.repost_count).toBe(1)
})

it('서버가 리포스트를 알려 주지 않으면 목록과 상세에 버튼과 숫자가 없다', async () => {
  for (const detail of [false, true]) {
    const show = more => open(() => import('../../src/components/common/PostCard.vue'), { post: post(more), detail, surface: 'home_recommended' })
    const without = (await show({ reposted_by_me: undefined })).html
    expect(button(without)).toBeUndefined()
    expect(without).not.toContain('리포스트')
    expect(without).toContain('aria-label="좋아요"')
    expect(button((await show()).html)).toContain('aria-pressed="false"')
  }
})

it('내 글은 누를 수 없고 광고 글에는 버튼이 없다', async () => {
  expect(button((await card()).html)).not.toContain('disabled')
  expect(button((await card({ author: { handle: 'me', nickname: '나', avatar_url: null } })).html)).toContain('disabled')
  expect(button((await card({ status: 'ad' })).html)).toBeUndefined()
})

it('리포스트한 사람을 글 위에 적고 글쓴이는 그대로 둔다', async () => {
  expect((await card()).html).not.toContain('님이 리포스트했어요')
  const { html } = await card({ reposted_by: { handle: 'friend', nickname: '친구', avatar_url: null } })
  expect(html).toMatch(/<a href="#\/profile\/friend"[^>]*>friend<\/a> 님이 리포스트했어요/)
  expect(html).toContain('href="#/profile/writer"')
})

it('프로필의 리포스트 탭은 그 회원의 목록을 읽고, 내 탭에서는 취소한 글을 바로 뺀다', async () => {
  const view = () => import('../../src/views/profile/ProfileView.vue')
  for (const [handle, left] of [['me', [4]], ['friend', [3, 4]]]) {
    const { state } = await open(view, { handle })
    state.show('reposts')
    await vi.waitFor(() => expect(state.loading.value).toBe(false))
    expect(calls.at(-1)).toEqual(['GET', `/api/users/${handle}/reposts`])
    state.list.value = [post({ reposted_by_me: true }), post({ id: 4, reposted_by_me: true })]
    state.list.value[0].reposted_by_me = false
    expect(state.shown.value.map(item => item.id)).toEqual(left)
    // 저장에 실패해 되돌아오면 제자리에 다시 나온다.
    state.list.value[0].reposted_by_me = true
    expect(state.shown.value.map(item => item.id)).toEqual([3, 4])
  }
})

it('내 저장됨 탭에서는 저장을 취소한 글을 바로 빼고, 실패하면 제자리에 되돌린다', async () => {
  const { state } = await open(() => import('../../src/views/profile/ProfileView.vue'), { handle: 'me' })
  state.show('saved')
  await vi.waitFor(() => expect(state.loading.value).toBe(false))
  state.list.value = [post({ bookmarked_by_me: true }), post({ id: 4, bookmarked_by_me: true })]
  state.list.value[0].bookmarked_by_me = false
  expect(state.shown.value.map(item => item.id)).toEqual([4])
  state.list.value[0].bookmarked_by_me = true
  expect(state.shown.value.map(item => item.id)).toEqual([3, 4])
})

it('카드에서 누른 것은 목록의 글에 남고, 실패하면 목록에서도 되돌린다', async () => {
  const { reactive } = await import('vue')
  const listed = reactive(post({ liked_by_me: false, bookmarked_by_me: false }))
  const { state } = await open(() => import('../../src/components/common/PostCard.vue'), { post: listed, surface: 'home_recommended' })
  await Promise.all([state.like(), state.bookmark(), state.repost()])
  const now = () => [listed.liked_by_me, listed.like_count, listed.bookmarked_by_me, listed.reposted_by_me, listed.repost_count]
  expect(now()).toEqual([true, 1, true, true, 5])
  broken = true
  await Promise.all([state.like(), state.bookmark(), state.repost()])
  expect(now()).toEqual([true, 1, true, true, 5])
})

it('반응을 저장하는 중에 글을 열면 저장이 끝난 뒤에 읽는다', async () => {
  const { posts } = await import('../../src/api/user')
  let finish
  fetch.mockImplementationOnce((url, options) => {
    calls.push([options.method, url])
    return new Promise(done => { finish = () => done({ ok: false, status: 503, json: async () => ({}) }) })
  })
  const liked = posts.like(3, true).catch(() => 'failed')
  const read = posts.get(3)
  await new Promise(done => setTimeout(done))
  expect(calls).toEqual([['PUT', '/api/posts/3/like']])
  finish()
  expect(await liked).toBe('failed')
  await read
  expect(calls.at(-1)).toEqual(['GET', '/api/posts/3'])
})

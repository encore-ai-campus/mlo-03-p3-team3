import { afterEach, expect, it, vi } from 'vitest'
import { collectPages, media, otherName } from '../../src/api/user'
import { countUnread, isMuted, muteRoom, recentSearches, saveRecent, session } from '../../src/stores/session'
import { alertLink, alertText, groupAlerts, settledFollows } from '../../src/views/notifications/group'
import { MAX_BYTES, pickImages } from '../../src/views/posts/images'
import { actionSteps, actionTitle, appealView } from '../../src/views/safety/text'

afterEach(() => vi.unstubAllGlobals())

it('핸들과 닉네임이 같으면 이름을 한 번만 보여 준다', () => {
  expect(otherName({ handle: 'test01', nickname: 'test01' })).toBe('')
  expect(otherName({ handle: 'test01', nickname: ' 테스트 ' })).toBe('테스트')
  expect(otherName({ handle: 'test01', nickname: '' })).toBe('')
  expect(otherName(null)).toBe('')
})

it('알림을 오늘·이번 주·이번 달·이전으로 묶고 빈 묶음은 뺀다', () => {
  const now = new Date(2026, 11, 21, 15)
  const at = (days, hours = 0) => new Date(2026, 11, 21 - days, 12 - hours).toISOString()
  const groups = groupAlerts([
    { id: 1, created_at: at(0) },
    { id: 2, created_at: at(3) },
    { id: 3, created_at: at(20) },
    { id: 4, created_at: at(60) },
  ], now)
  expect(groups.map(group => [group.label, group.items.map(item => item.id)])).toEqual([
    ['오늘', [1]], ['이번 주', [2]], ['이번 달', [3]], ['이전', [4]],
  ])
  expect(groupAlerts([{ id: 5, created_at: at(1) }], now).map(group => group.label)).toEqual(['이번 주'])
})

it('알림 문구는 묶음 인원을 표시하고 대상에 맞는 화면으로 연결한다', () => {
  const actor = { handle: 'friend' }
  expect(alertText({ type: 'like', actor, group_count: 3 }).who).toBe('friend님 외 2명')
  expect(alertText({ type: 'repost', actor, group_count: 3 })).toEqual({ who: 'friend님 외 2명', text: '회원님의 게시물을 리포스트했어요.' })
  expect(alertText({ type: 'follow', actor, group_count: 1 }).who).toBe('friend님')
  // 같은 사람이 팔로우를 취소했다 다시 해도 수가 오른다. 다른 사람이 아니다.
  expect(alertText({ type: 'follow', actor, group_count: 2 }).who).toBe('friend님')
  expect(alertLink({ target_type: 'post', target_id: 7 })).toBe('#/post/7')
  expect(alertLink({ target_type: 'room', target_id: 3 })).toBe('#/messages/room-3')
  expect(alertLink({ target_type: 'user', actor })).toBe('#/profile/friend')
  expect(alertLink({ target_type: 'action', target_id: 5 })).toBe('#/settings/actions')
})

it('사진은 형식·크기·장수를 먼저 거른다', () => {
  const file = (type, size = 10) => ({ type, size })
  const ok = pickImages(0, [file('image/jpeg'), file('image/png'), file('image/webp')])
  expect(ok.accepted).toHaveLength(3)
  expect(ok.message).toBe('')
  expect(pickImages(0, [file('image/svg+xml')]).message).toContain('JPEG, PNG, WebP')
  expect(pickImages(0, [file('image/gif')]).accepted).toHaveLength(0)
  expect(pickImages(0, [file('image/jpeg', MAX_BYTES + 1)]).message).toContain('5MB')
  const full = pickImages(3, [file('image/jpeg'), file('image/jpeg')])
  expect(full.accepted).toHaveLength(1)
  expect(full.message).toContain('최대 4장')
})

it('사진 업로드는 multipart로 보내고 실패하면 상태 코드를 남긴다', async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce({ ok: true, json: async () => ({ id: 12, url: '/media/x.webp' }) })
    .mockResolvedValueOnce({ ok: false, status: 404, json: async () => ({ detail: 'Not Found' }) })
  vi.stubGlobal('fetch', fetch)
  const blob = new Blob(['x'], { type: 'image/png' })
  await expect(media.upload(blob)).resolves.toEqual({ id: 12, url: '/media/x.webp' })
  const [url, options] = fetch.mock.calls[0]
  expect(url).toBe('/api/media')
  expect(options.method).toBe('POST')
  expect(options.body).toBeInstanceOf(FormData)
  expect(options.headers).toBeUndefined()
  await expect(media.upload(blob)).rejects.toMatchObject({ status: 404 })
})

it('최근 검색은 계정마다 따로 저장하고 예전 공용 기록은 지운다', () => {
  const store = new Map([['tmi.recent-search.v1', JSON.stringify(['test01'])]])
  vi.stubGlobal('localStorage', {
    getItem: key => store.get(key) ?? null,
    setItem: (key, value) => store.set(key, value),
    removeItem: key => store.delete(key),
  })
  session.user = null
  expect(recentSearches()).toEqual([])
  session.user = { handle: 'alpha' }
  expect(recentSearches()).toEqual([])
  expect(store.has('tmi.recent-search.v1')).toBe(false)
  saveRecent(['점심'])
  session.user = { handle: 'beta' }
  expect(recentSearches()).toEqual([])
  session.user = { handle: 'alpha' }
  expect(recentSearches()).toEqual(['점심'])
  session.user = null
})

it('커서 목록을 끝까지 모으되 쪽 수 상한을 지킨다', async () => {
  const pages = { undefined: { items: [1, 2], next_cursor: 'b' }, b: { items: [3], next_cursor: 'c' }, c: { items: [4], next_cursor: null } }
  const load = vi.fn(cursor => Promise.resolve(pages[cursor]))
  await expect(collectPages(load)).resolves.toEqual([1, 2, 3, 4])
  expect(load).toHaveBeenCalledTimes(3)
  await expect(collectPages(load, 2)).resolves.toEqual([1, 2, 3])
})

it('내 조치는 조치와 이의제기 상태를 문장으로 바꾸고 모르는 값에도 깨지지 않는다', () => {
  expect(actionTitle({ action_type: 'warn', target_type: 'post' })).toBe('내 게시물에 경고를 받았어요')
  expect(actionTitle({ action_type: 'warn', target_type: 'user' })).toBe('계정에 경고를 받았어요')
  expect(actionTitle({ action_type: 'hide', target_type: 'comment' })).toBe('내 댓글이 숨겨졌어요')
  expect(actionTitle({ action_type: 'new_type', target_type: 'post' })).toBe('운영팀이 조치했어요')
  expect(appealView('received')).toMatchObject({ label: '이의제기 접수됨', open: true })
  expect(appealView('upheld')).toMatchObject({ label: '원래 조치 유지', open: false })
  expect(appealView('unknown')).toMatchObject({ label: '이의제기 처리 중', open: true })
})

it('내 조치는 받은 날부터 이의제기 결과까지 순서대로 보여 준다', () => {
  const action = { created_at: '2026-12-21T08:13:00Z', appeal_status: null }
  expect(actionSteps(action)).toEqual([])
  const received = actionSteps({ ...action, appeal_status: 'received' }, { created_at: '2026-12-22T01:00:00Z', decided_at: null })
  expect(received.map(step => [step.label, step.done])).toEqual([['조치를 받았어요', true], ['이의제기를 보냈어요', true], ['이의제기 접수됨', false]])
  expect(received[1].at).toBe('2026-12-22T01:00:00Z')
  const decided = actionSteps({ ...action, appeal_status: 'reversed' }, { created_at: '2026-12-22T01:00:00Z', decided_at: '2026-12-23T01:00:00Z', decision_note: '확인했어요' })
  expect(decided[2]).toMatchObject({ label: '조치 취소됨', done: true, at: '2026-12-23T01:00:00Z', note: '확인했어요' })
  // 이의제기 목록을 못 불러와도 단계는 그대로 보인다.
  expect(actionSteps({ ...action, appeal_status: 'in_review' })).toHaveLength(3)
})

it('이미 팔로우한 사람의 팔로우 알림은 확인한 것으로 본다', () => {
  const follow = (id, handle, more = {}) => ({ id, type: 'follow', read: false, group_count: 1, actor: { handle }, ...more })
  const items = [
    follow(1, 'minji'), follow(2, 'doyun'), follow(3, 'minji', { read: true }), follow(4, 'minji', { type: 'like' }),
    // 팔로우 알림은 사람마다 하나라 다시 팔로우해 수가 올라도 같은 사람이다.
    follow(5, 'minji', { group_count: 3 }), follow(6, 'x', { actor: null }),
  ]
  expect(settledFollows(items, new Set(['minji']))).toEqual([1, 5])
})

it('알림을 끈 대화방은 메뉴의 읽지 않은 수에서 빼고 계정마다 따로 기억한다', () => {
  const store = new Map()
  vi.stubGlobal('localStorage', { getItem: key => store.get(key) ?? null, setItem: (key, value) => store.set(key, value) })
  const rooms = [{ id: 1, unread_count: 2 }, { id: 2, unread_count: 3 }]
  session.user = { handle: 'alpha' }
  expect(countUnread(rooms)).toBe(5)
  muteRoom(2, true)
  expect(isMuted(2)).toBe(true)
  expect(countUnread(rooms)).toBe(2)
  session.user = { handle: 'beta' }
  expect(countUnread(rooms)).toBe(5)
  session.user = { handle: 'alpha' }
  muteRoom(2, false)
  expect(countUnread(rooms)).toBe(5)
  session.user = null
})

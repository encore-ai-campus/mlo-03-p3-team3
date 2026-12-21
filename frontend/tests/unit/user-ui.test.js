import { afterEach, expect, it, vi } from 'vitest'
import { media, otherName } from '../../src/api/user'
import { alertLink, alertText, groupAlerts } from '../../src/views/notifications/group'
import { MAX_BYTES, pickImages } from '../../src/views/posts/images'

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
  expect(alertText({ type: 'follow', actor, group_count: 1 }).who).toBe('friend님')
  expect(alertLink({ target_type: 'post', target_id: 7 })).toBe('#/post/7')
  expect(alertLink({ target_type: 'room', target_id: 3 })).toBe('#/messages/room-3')
  expect(alertLink({ target_type: 'user', actor })).toBe('#/profile/friend')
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

import { describe, it, expect, vi, afterEach } from 'vitest'
import { login, loginEmail, landing, api } from '../../src/api/admin/session'

afterEach(() => vi.unstubAllGlobals())
describe('공용 인증', () => {
  it('개발 환경의 admin만 시연 계정으로 연결한다', () => {
    expect(loginEmail('admin', true)).toBe('admin@demo.test')
    expect(loginEmail('admin', false)).toBe('admin')
    expect(loginEmail('me@example.test', true)).toBe('me@example.test')
  })
  it('공용 로그인에 쿠키와 입력값을 전달한다', async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ role: 'admin' }))
    vi.stubGlobal('fetch', fetch)
    const result = await login('admin', 'example')
    expect(fetch.mock.calls[0][0]).toBe('/api/auth/login')
    expect(JSON.parse(fetch.mock.calls[0][1].body).email).toBe('admin@demo.test')
    expect(landing(result.role)).toBe('/admin')
    expect(landing('member')).toBe('/')
  })
  it('로그아웃과 접근 거절을 구분한다', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(Response.json({detail:'권한 없음'}, {status:403})))
    expect(await api('auth/logout', { method:'POST' })).toBeNull()
    await expect(api('admin/access')).rejects.toMatchObject({status:403})
  })
})

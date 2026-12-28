import { afterEach, expect, it, vi } from 'vitest'
import { campaigns } from '../../src/api'

afterEach(() => vi.unstubAllGlobals())

it('광고주 서버의 같은 출처 API에서 캠페인을 가져온다', async () => {
  const body = { advertiser: '테스트 광고주', items: [] }
  const fetch = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => body })
  vi.stubGlobal('fetch', fetch)
  await expect(campaigns()).resolves.toEqual(body)
  expect(fetch).toHaveBeenCalledWith('/api/advertiser/campaigns?size=100', undefined)
})

it('접근 권한 오류를 빈 캠페인 목록과 구분한다', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
    ok: false, status: 403, json: async () => ({ detail: '권한이 없습니다.' }),
  }))
  await expect(campaigns()).rejects.toMatchObject({ status: 403, message: '권한이 없습니다.' })
})

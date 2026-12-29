import { afterEach, describe, expect, it, vi } from 'vitest'
import { createPost } from '../../src/api/posts'

describe('createPost', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('POST /api/posts로 JSON을 보내고 응답을 반환한다', async () => {
    const created = { id: 1, title: '제목', content: '본문' }
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => created })
    vi.stubGlobal('fetch', fetchMock)

    await expect(createPost({ title: '제목', content: '본문' })).resolves.toEqual(created)
    expect(fetchMock).toHaveBeenCalledWith('/api/posts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: '제목', content: '본문' }),
    })
  })

  it('실패 응답이면 상태 코드를 담은 오류를 던진다', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 503 }))

    await expect(createPost({ title: '제목', content: '본문' })).rejects.toThrow('HTTP 503')
  })
})

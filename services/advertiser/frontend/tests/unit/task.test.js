import { expect, it, vi } from 'vitest'
import { useTask } from '../../src/task'

it('실패하면 문구를 남기고, 로그인이 끝났으면 expired만 알린다', async () => {
  const emit = vi.fn()
  const { busy, error, run } = useTask(emit, err => err.status === 413 ? '너무 커요' : err.message)
  const running = run(async () => { throw Object.assign(new Error('큼'), { status: 413 }) })
  expect(busy.value).toBe(true)
  await running
  expect([busy.value, error.value]).toEqual([false, '너무 커요'])
  await run(async () => { throw Object.assign(new Error('만료'), { status: 401 }) })
  expect(error.value).toBe('')
  expect(emit.mock.calls).toEqual([['expired']])
})

it('늦게 끝난 이전 요청은 상태를 바꾸지 않는다', async () => {
  const { busy, error, run } = useTask(vi.fn())
  let failOld, finishNew
  const old = run(() => new Promise((_, reject) => { failOld = reject }))
  const latest = run(async current => {
    await new Promise(resolve => { finishNew = resolve })
    expect(current()).toBe(true)
  })
  failOld(new Error('늦은 오류'))
  await old
  expect([busy.value, error.value]).toEqual([true, ''])
  finishNew()
  await latest
  expect(busy.value).toBe(false)
})

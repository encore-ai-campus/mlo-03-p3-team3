import { fileURLToPath } from 'node:url'
import { build } from 'vite'
import { expect, it } from 'vitest'

const root = fileURLToPath(new URL('../..', import.meta.url))

it('계정 성장 운영 번들이 관리자 API를 포함하고 모의 자료가 빠져 있다', async () => {
  const result = await build({ root, logLevel: 'silent', build: { write: false } })
  const files = [result].flat().flatMap(item => item.output)
  expect(files.some(file => file.fileName.includes('creators'))).toBe(true)
  expect(files.some(file => file.code?.includes('admin/creators'))).toBe(true)
  for (const file of files) expect(file.code ?? String(file.source)).not.toMatch(/creatorsMock|mockApi|윤슬/)
}, 30000)

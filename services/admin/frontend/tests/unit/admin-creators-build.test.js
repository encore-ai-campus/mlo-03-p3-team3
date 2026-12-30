import { fileURLToPath } from 'node:url'
import { build } from 'vite'
import { afterEach, expect, it } from 'vitest'
import { creatorMock } from '../../vite.config.js'

const root = fileURLToPath(new URL('../..', import.meta.url))
const markers = /creatorsMock|resetMock|mockApi|seed-1|윤슬/

afterEach(() => { delete process.env.VITE_CREATOR_MOCK })

it('모의 자료는 개발 서버(serve)에서만 켜진다', () => {
  const on = { VITE_CREATOR_MOCK: '1' }
  expect(creatorMock('serve', 'development', on)).toBe(true)
  expect(creatorMock('serve', 'development', {})).toBe(false)
  expect(creatorMock('serve', 'test', on)).toBe(false)
  for (const mode of ['production', 'development', 'test']) expect(creatorMock('build', mode, on)).toBe(false)
})

it.each(['production', 'development', 'test'])('VITE_CREATOR_MOCK=1로 %s 모드 빌드를 해도 모의 코드가 없다', async mode => {
  process.env.VITE_CREATOR_MOCK = '1'
  const result = await build({ root, mode, logLevel: 'silent', build: { write: false } })
  const files = [result].flat().flatMap(item => item.output)
  expect(files.some(file => file.fileName.includes('creators'))).toBe(true)
  for (const file of files) expect(file.code ?? String(file.source)).not.toMatch(markers)
}, 30000)

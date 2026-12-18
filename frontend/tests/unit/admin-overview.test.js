import {expect,it} from 'vitest'
import { cards, when } from '../../src/views/admin/format'

it('0은 표시하고 권한 밖 지표는 생성하지 않는다', () => {
  const data = cards({pending: 0})
  expect(data).toHaveLength(1)
  expect(data[0].value).toBe('0')
  expect(when('2026-12-18T15:03:00Z')).toContain('19')
})

import { expect, it } from 'vitest'
import { sectionFor } from '../../src/views/admin/sections'
it('허용된 메뉴 외의 주소는 개요로 되돌린다', () => {
  expect(sectionFor('#reports', ['overview','reports'])).toBe('reports')
  expect(sectionFor('#users', ['overview','statistics'])).toBe('overview')
  expect(sectionFor('#missing', ['overview'])).toBe('overview')
})

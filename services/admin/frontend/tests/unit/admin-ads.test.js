import { expect, it } from 'vitest'
import { decisions } from '../../src/views/admin/ads'

it('심사 상태마다 할 수 있는 결정만 준다', () => {
  const keys = status => decisions(status).map(([key]) => key)
  expect(keys('pending')).toEqual(['approved', 'rejected'])
  expect(keys('approved')).toEqual(['suspended'])
  expect(keys('suspended')).toEqual(['approved', 'rejected'])
  expect(keys('rejected')).toEqual([])
})

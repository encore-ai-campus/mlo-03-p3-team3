import { expect, it } from 'vitest'
import { actionsFor, changeText, chart, daysLeft, snsUrl, STATES } from '../../src/campaign'

it('상태마다 할 수 있는 일만 보여 준다', () => {
  const steps = state => actionsFor(state).map(([step]) => step)
  expect(steps('ready')).toEqual(['start', 'end'])
  expect(steps('active')).toEqual(['pause', 'end'])
  expect(steps('paused')).toEqual(['resume', 'end'])
  expect(steps('in_review')).toEqual(['end'])
  expect(steps('ended')).toEqual([])
  expect(Object.keys(STATES)).toContain('preparing')
})

it('비교할 기간에 기록이 없으면 증감률을 만들지 않는다', () => {
  expect(changeText(15, 10)).toBe('이전 기간보다 50% 늘었어요')
  expect(changeText(5, 10)).toBe('이전 기간보다 50% 줄었어요')
  expect(changeText(10, 10)).toBe('이전 기간과 같아요')
  expect(changeText(10, 0)).toBe('')
})

it('차트는 가장 큰 날을 위에, 0을 바닥에 그린다', () => {
  const { points, top } = chart([{ date: '2026-12-01', served: 0 }, { date: '2026-12-02', served: 87 }])
  expect(top).toBe(100)
  expect(points.map(({ x, y }) => [x, y])).toEqual([[0, 100], [100, 13]])
  expect(chart([{ date: '2026-12-01', served: 0 }]).points[0]).toMatchObject({ x: 0, y: 100 })
})

it('남은 날을 올림해 센다', () => {
  const now = new Date('2026-12-28T00:00:00Z')
  expect(daysLeft('2026-12-30T01:00:00Z', now)).toBe(3)
  expect(daysLeft('2026-12-27T00:00:00Z', now)).toBe(0)
})

it('SNS 주소는 광고주 주소에서 만들고 로컬 설정이 있으면 그것을 쓴다', () => {
  expect(snsUrl('ads.mytmi.kro.kr')).toBe('https://www.mytmi.kro.kr')
  expect(snsUrl('localhost', 'http://localhost:15173')).toBe('http://localhost:15173')
})

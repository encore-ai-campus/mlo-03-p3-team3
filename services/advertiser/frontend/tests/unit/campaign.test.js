import { expect, it } from 'vitest'
import { actionsFor, adType, addTags, audienceText, changed, changeText, chart, clickRate, creativeForm, creativeOf, dayEnd, dayStart, daysLeft, kstDay, lastDays, needsSubmit, nextDay, periodText, snsUrl, STATES, targetingOf, wonText } from '../../src/campaign'

it('상태마다 할 수 있는 일만 보여 준다', () => {
  const steps = state => actionsFor(state).map(([step]) => step)
  expect(steps('ready')).toEqual(['pause', 'end'])
  expect(steps('active')).toEqual(['pause', 'end'])
  expect(steps('exhausted')).toEqual(['pause', 'end'])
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

it('운영팀이 중단한 광고는 끝내기만 할 수 있다', () => {
  expect(actionsFor('suspended').map(([step]) => step)).toEqual(['end'])
})

it('본 횟수가 없으면 클릭률을 만들지 않는다', () => {
  expect(clickRate({ viewable: 200, clicks: 5 })).toBe('2.5%')
  expect(clickRate({ viewable: 0, clicks: 0 })).toBe('-')
  expect(clickRate(null)).toBe('-')
})

it('조회 기간은 한국 시간 오늘을 포함한다', () => {
  // 한국 시간 1월 1일 0시 30분
  expect(lastDays(7, Date.parse('2026-12-31T15:30:00Z'))).toEqual({ from: '2026-12-26', until: '2027-01-01' })
  expect(nextDay('2026-12-31')).toBe('2027-01-01')
})

it('고른 날짜는 한국 시간 그날의 처음과 끝이다', () => {
  expect(new Date(dayStart('2026-12-28')).toISOString()).toBe('2026-12-27T15:00:00.000Z')
  expect(kstDay(dayEnd('2026-12-31'))).toBe('2026-12-31')
  expect(kstDay('2026-12-31T15:00:00Z')).toBe('2027-01-01')
})

it('승인 전에는 기간의 길이를, 승인 뒤에는 날짜를 보여 준다', () => {
  const item = { state: 'in_review', starts_at: dayStart('2026-12-28'), ends_at: dayEnd('2027-01-03') }
  expect(periodText(item)).toBe('기간 7일')
  expect(periodText({ ...item, state: 'ready' })).toBe('12월 28일부터 1월 3일까지')
})

it('바뀐 항목만 보낸다', () => {
  const before = { name: '가', ids: ['a'], media_id: 3 }
  expect(changed({ name: '가', ids: ['a'], media_id: 3 }, before)).toEqual({})
  expect(changed({ name: '나', ids: ['a', 'b'], media_id: null }, before)).toEqual({ name: '나', ids: ['a', 'b'], media_id: null })
})

it('심사를 받지 않은 내용이 있을 때만 심사 요청을 권한다', () => {
  const groups = status => [{ enabled: true, creatives: [{ enabled: true, review_status: status }] }]
  const item = { state: 'active', review_status: 'APPROVED' }
  expect(needsSubmit(item, groups('APPROVED'))).toBe(false)
  expect(needsSubmit(item, groups('DRAFT'))).toBe(true)
  expect(needsSubmit(item, [{ ...groups('DRAFT')[0], enabled: false }])).toBe(false)
  expect(needsSubmit({ state: 'preparing', review_status: 'DRAFT' }, groups('APPROVED'))).toBe(true)
  expect(needsSubmit({ state: 'in_review', review_status: 'PENDING' }, groups('PENDING'))).toBe(false)
  expect(needsSubmit({ state: 'ended', review_status: 'DRAFT' }, groups('DRAFT'))).toBe(false)
})

it('누구에게 보이는지 말로 적는다', () => {
  const names = { pets: '반려동물' }
  expect(audienceText({ interest_ids: [] }, names)).toBe('모든 회원')
  expect(audienceText({ interest_ids: ['pets', 'old'] }, names)).toBe('반려동물, old에 관심 있는 회원')
  expect(audienceText({ interest_ids: [], tags: ['카페'] }, names)).toBe('#카페에 관심 있는 회원')
  expect(audienceText({ interest_ids: ['pets'], tags: ['카페', '빵'] }, names)).toBe('반려동물, #카페, #빵에 관심 있는 회원')
})

it('적은 글을 태그로 나누고 같은 태그는 한 번만 넣는다', () => {
  expect(addTags(['카페'], '#원두 카페, Cat cat', 20)).toEqual(['카페', '원두', 'Cat'])
  expect(addTags(['카페'], ' # ', 20)).toEqual(['카페'])
  expect(addTags(['카페'], '원두 라떼', 2)).toEqual(['카페', '원두'])
})

it('고른 대상만 보내고, 아무것도 고르지 않으면 막는다', () => {
  const form = { interest_ids: ['pets'], tags: ['카페'] }
  const sent = audience => targetingOf({ ...form, audience })
  expect(sent('all')).toEqual({ interest_ids: [], tags: [], placements: ['FEED'] })
  expect(sent('tag')).toEqual({ interest_ids: [], tags: ['카페'], placements: ['FEED'] })
  expect(sent('interest')).toEqual({ interest_ids: ['pets'], tags: [], placements: ['FEED'] })
  expect(() => targetingOf({ audience: 'tag', interest_ids: [], tags: [] })).toThrow('태그를 하나 이상')
})

it('빠진 금액은 0원과 구분한다', () => {
  expect(wonText(-1200)).toBe('-1,200원')
  expect(wonText(0)).toBe('0원')
  expect(wonText(null)).toBe('-')
})

it('광고 유형에 맞는 연결만 보내고, 고칠 때는 바뀐 것만 보낸다', () => {
  const row = { landing_type: 'url', link_type: 'site', landing_url: 'https://github.com/a', headline: '제목', body: '설명', media_id: 3 }
  const before = creativeForm(row)
  const edit = next => changed(creativeOf({ ...before, ...next }), creativeOf(before))
  expect(creativeOf(before)).toEqual({ landing_type: 'url', link_type: 'site', landing_url: 'https://github.com/a', headline: '제목', body: '설명', media_id: 3 })
  expect(edit({})).toEqual({})
  expect(edit({ type: 'recruit' })).toEqual({ link_type: 'recruit' })
  expect(edit({ type: 'profile' })).toEqual({ landing_type: 'profile' })
  expect(adType({ landing_type: 'profile', link_type: 'site' }).button).toBe('프로필 보기')
  expect(creativeForm().type).toBe('site')
})

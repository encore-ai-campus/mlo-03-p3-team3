import { afterEach, expect, it, vi } from 'vitest'
import {
  creatorId, detailPath, listPath, pendingReview, resetReviewKeys, reviewSignature, reviewsPath, submitReview,
} from '../../src/api/admin/creators'
import { authorName, canReview, change, mondayOf, percent, series, trend, weekOptions, withPreview } from '../../src/views/admin/creators'

const authorId = '9007199254741091'
const week = '2026-12-21'
const body = {
  week_start: week, decision: 'held', note: ' 확인 ',
  expected_publication_id: '5', expected_review_id: null,
}
const uuid = '0d3a89ad-c5b7-4d87-89ec-a8bcb134ddfe'
const second = '1d3a89ad-c5b7-4d87-89ec-a8bcb134ddfe'
const response = (data, status = 200) => new Response(JSON.stringify(data), { status })

afterEach(() => {
  resetReviewKeys()
  vi.unstubAllGlobals()
})

it('서버 기본값 생략과 0을 구분하고 정렬·제재·커서를 전달한다', () => {
  expect(listPath({ week })).toBe('admin/creators?sort=consistency&limit=20&week=' + week)
  expect(listPath({ week, sort: 'follower_net', minActiveWeeks: 0, hideSanctioned: true, cursor: 'a-b' }))
    .toBe('admin/creators?sort=follower_net&limit=20&week=' + week + '&min_active_weeks=0&hide_sanctioned=true&cursor=a-b')
})

it('선택한 주까지의 상세와 두 가지 이력 범위를 문자열 ID로 조회한다', () => {
  expect(creatorId(authorId)).toBe(authorId)
  expect(creatorId('18446744073709551615')).toBe('18446744073709551615')
  expect(creatorId('18446744073709551616')).toBeNull()
  expect(creatorId('01')).toBeNull()
  expect(detailPath(authorId, { until: week })).toBe('admin/creators/' + authorId + '?weeks=12&until=' + week)
  expect(reviewsPath({ week, authorId, cursor: 'next' }))
    .toBe('admin/creators/reviews?week=' + week + '&author_id=' + authorId + '&cursor=next')
  expect(reviewsPath({ authorId })).toBe('admin/creators/reviews?author_id=' + authorId)
  expect(reviewsPath()).toBe('')
})

it('POST가 정규 입력과 기대 판본을 전송하고 서버 문자열 ID를 유지한다', async () => {
  const fetch = vi.fn().mockResolvedValue(response({ id: authorId, note: '확인' }, 201))
  vi.stubGlobal('fetch', fetch)
  vi.stubGlobal('window', new EventTarget())
  expect(await submitReview(authorId, body, () => uuid)).toEqual({ id: authorId, note: '확인' })
  expect(fetch).toHaveBeenCalledWith('/api/admin/creators/' + authorId + '/reviews', expect.objectContaining({
    method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': uuid },
    body: JSON.stringify({ ...body, note: '확인' }),
  }))
  expect(pendingReview(authorId, week)).toBeNull()
})

it('응답 유실 후 상세를 다시 열어도 같은 입력과 키로 결과를 확인한다', async () => {
  const fetch = vi.fn()
    .mockRejectedValueOnce(new TypeError('network'))
    .mockResolvedValueOnce(response({ detail: '다시 시도해 주세요.' }, 503))
    .mockResolvedValueOnce(response({ id: '1', is_current: true }))
  vi.stubGlobal('fetch', fetch)
  vi.stubGlobal('window', new EventTarget())
  await expect(submitReview(authorId, body, () => uuid)).rejects.toThrow('network')
  expect(pendingReview(authorId, week)).toEqual({ body: { ...body, note: '확인' }, key: uuid })
  await expect(submitReview(authorId, { ...body, expected_review_id: '1' })).rejects.toThrow('결과를 먼저')
  const saved = pendingReview(authorId, week)
  await expect(submitReview(authorId, saved.body, () => second)).rejects.toMatchObject({ status: 503 })
  expect(await submitReview(authorId, saved.body, () => second)).toEqual({ id: '1', is_current: true })
  expect(fetch.mock.calls.map(([, opts]) => opts.headers['Idempotency-Key'])).toEqual([uuid, uuid, uuid])
  expect(pendingReview(authorId, week)).toBeNull()
})

it('판본 충돌 후 새 근거로 확인한 요청은 새 키를 발급한다', async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(response({ detail: '갱신', code: 'CREATOR_PUBLICATION_CHANGED' }, 409))
    .mockResolvedValueOnce(response({ id: '2' }, 201))
  vi.stubGlobal('fetch', fetch)
  vi.stubGlobal('window', new EventTarget())
  await expect(submitReview(authorId, body, () => uuid)).rejects.toMatchObject({ code: 'CREATOR_PUBLICATION_CHANGED' })
  expect(pendingReview(authorId, week)).toBeNull()
  await submitReview(authorId, { ...body, expected_publication_id: '6' }, () => second)
  expect(fetch.mock.calls[1][1].headers['Idempotency-Key']).toBe(second)
})

it('요청 비교는 문자열 ID, 게시 번호, 심사 ID와 정규화 메모를 포함한다', () => {
  expect(reviewSignature(authorId, body)).toBe(reviewSignature(authorId, { ...body, note: '확인' }))
  expect(reviewSignature(authorId, body)).not.toBe(reviewSignature('9007199254741092', body))
  expect(reviewSignature(authorId, body)).not.toBe(reviewSignature(authorId, { ...body, expected_review_id: '2' }))
  expect(reviewSignature(authorId, body)).not.toBe(reviewSignature(authorId, { ...body, expected_publication_id: '6' }))
})

it('주 경계, 게시 상태, 활동 결측과 수치 0을 구별한다', () => {
  expect(mondayOf(Date.parse('2026-12-27T14:59:59.999Z'))).toBe(week)
  expect(weekOptions(Date.parse('2026-12-27T15:00:00Z'))[0]).toBe(week)
  const rows = trend([{ week_start: week, is_final: true, engagement_rate: '0.0000' }], [
    { week_start: '2026-12-07', publication_state: 'unpublished' },
    { week_start: '2026-12-14', publication_state: 'final' },
    { week_start: week, publication_state: 'final' },
  ])
  expect(rows.map(row => row.publication_state)).toEqual(['unpublished', 'final', 'final'])
  expect(series(rows, row => percent(row.engagement_rate)).map(p => p.value)).toEqual([null, null, 0])
  expect(change('1.2500')).toBe('+25%')
  expect(change(null)).toBe('비교 불가')
})

it('현재 핸들과 닉네임의 빈 값을 다루고 분석가를 조회 역할로 표시한다', () => {
  expect(authorName({ author_id: authorId, author_handle: 'creator', author_nickname: null })).toBe('@creator')
  expect(authorName({ author_id: authorId })).toBe('계정 ' + authorId)
  expect(canReview('analyst')).toBe(false)
  expect(canReview('operator')).toBe(true)
})

it('마감 전 미리 보기 주는 게시됐을 때만 맨 앞에 한 번 더한다', () => {
  const closed = weekOptions(Date.parse('2026-12-30T03:00:00Z'))
  expect(closed[0]).toBe('2026-12-21')
  expect(withPreview(closed, null)).toBe(closed)
  expect(withPreview(closed, '2026-12-28').slice(0, 2)).toEqual(['2026-12-28', '2026-12-21'])
  expect(withPreview(closed, '2026-12-21')).toBe(closed)
})

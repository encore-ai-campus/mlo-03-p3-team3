import { api } from './session'
import { useResource } from './resource'

/**
 * @typedef {'consistency'|'engagement_change'|'follower_net'} CreatorSort
 * @typedef {'unreviewed'|'approved'|'held'|'stale'} ReviewState
 * @typedef {{author_id: string, author_handle: string|null, author_nickname: string|null}} AuthorDisplay
 * @typedef {object} WeekPublication
 * @property {string} week_start KST 월요일
 * @property {'unpublished'|'provisional'|'final'} publication_state
 * @property {boolean|null} is_final
 * @property {string|null} publication_id
 * @property {string|null} metric_version
 * @property {string|null} computed_at
 * @property {{checks: {check_id: string, severity: 'warning', status: 'fail'|'error'}[]}|null} quality_warning
 * @typedef {AuthorDisplay & {
 *   week_start: string, publication_id: string, metric_version: string, computed_at: string, is_final: boolean,
 *   post_count: number, hidden_post_count: number, received_exposure_count: number, received_view_count: number,
 *   viewer_count: number, received_like_count: number, received_bookmark_count: number, received_comment_count: number,
 *   received_follow_count: number, follower_count: number|null, lost_follower_count: number|null, follower_net: number|null,
 *   engagement_rate: string|null, engagement_change_ratio: string|null, engagement_up_streak_weeks: number,
 *   active_week_count_8w: number, history_week_count: number, sanction_count: number|null, is_suspended: boolean|null,
 *   is_virtual: boolean|null, latest_review_id: string|null, review_state: ReviewState
 * }} CreatorWeek
 * @typedef {WeekPublication & {
 *   applied_filters: {min_active_weeks: number, hide_sanctioned: boolean},
 *   summary: {author_count: number, candidate_count: number, approved_count: number, held_count: number}|null,
 *   items: CreatorWeek[], next_cursor: string|null
 * }} CreatorList
 * @typedef {AuthorDisplay & {
 *   from_week: string, until_week: string, publications: WeekPublication[], weeks: CreatorWeek[]
 * }} CreatorDetail
 * @typedef {{id: string, author_id: string, week_start: string, decision: 'approved'|'held', note: string|null,
 *   reviewer_id: string|null, reviewer_label: string|null, publication_id: string, metric_version: string,
 *   metric_computed_at: string, created_at: string, is_current: boolean}} CreatorReview
 * @typedef {{week_start: string, decision: 'approved'|'held', note: string|null,
 *   expected_publication_id: string, expected_review_id: string|null}} ReviewInput
 */

export const creatorId = value => typeof value === 'string' && /^[1-9][0-9]{0,19}$/.test(value)
  && (value.length < 20 || value <= '18446744073709551615') ? value : null

export function listPath({ week, sort = 'consistency', minActiveWeeks, hideSanctioned = false, limit = 20, cursor }) {
  const params = new URLSearchParams({ sort, limit: String(limit) })
  if (week) params.set('week', week)
  if (minActiveWeeks != null) params.set('min_active_weeks', String(minActiveWeeks))
  if (hideSanctioned) params.set('hide_sanctioned', 'true')
  if (cursor) params.set('cursor', cursor)
  return 'admin/creators?' + params
}

export function detailPath(authorId, { until, weeks = 12 } = {}) {
  if (!creatorId(authorId)) return ''
  const params = new URLSearchParams({ weeks: String(weeks) })
  if (until) params.set('until', until)
  return 'admin/creators/' + authorId + '?' + params
}

export function reviewsPath({ week, authorId, cursor, limit } = {}) {
  const params = new URLSearchParams()
  if (!week && !creatorId(authorId)) return ''
  if (week) params.set('week', week)
  if (creatorId(authorId)) params.set('author_id', authorId)
  if (cursor) params.set('cursor', cursor)
  if (limit != null) params.set('limit', String(limit))
  return 'admin/creators/reviews?' + params
}

export const useCreators = (path, onStale) => useResource(path, undefined, async (url, options) => {
  try {
    return await api(url, options)
  } catch (err) {
    if (!options.signal.aborted && err.code === 'CREATOR_CURSOR_STALE') onStale()
    throw err
  }
})
export const useCreator = path => useResource(path)
export const useCreatorReviews = (path, onStale) => useCreators(path, onStale)

/** @param {string} authorId @param {ReviewInput} body @returns {Promise<CreatorReview>} */
export async function reviewCreator(authorId, body, key) {
  const result = await api('admin/creators/' + encodeURIComponent(authorId) + '/reviews', { method: 'POST', body, key })
  if (!creatorId(result?.id)) throw new Error('심사 응답을 확인하지 못했습니다.')
  return result
}

const pending = new Map()
const reviewSlot = (authorId, week) => JSON.stringify([authorId, week])
export const pendingReview = (authorId, week) => pending.get(reviewSlot(authorId, week)) ?? null
export const resetReviewKeys = () => pending.clear()
export function normalizeReview(body) {
  return {
    week_start: body.week_start, decision: body.decision, note: body.note?.trim() || null,
    expected_publication_id: body.expected_publication_id, expected_review_id: body.expected_review_id,
  }
}
export const reviewSignature = (authorId, body) => JSON.stringify([authorId, normalizeReview(body)])

export async function submitReview(authorId, body, makeKey = () => crypto.randomUUID()) {
  const slot = reviewSlot(authorId, body.week_start)
  const input = normalizeReview(body)
  const existing = pending.get(slot)
  if (existing && reviewSignature(authorId, existing.body) !== reviewSignature(authorId, input)) {
    throw new Error('앞서 보낸 심사의 결과를 먼저 확인해 주세요.')
  }
  const attempt = existing ?? { body: input, key: makeKey() }
  pending.set(slot, attempt)
  try {
    const result = await reviewCreator(authorId, attempt.body, attempt.key)
    if (pending.get(slot) === attempt) pending.delete(slot)
    return result
  } catch (err) {
    if (err.status >= 400 && err.status < 500 && err.status !== 408 && pending.get(slot) === attempt) {
      pending.delete(slot)
    }
    throw err
  }
}

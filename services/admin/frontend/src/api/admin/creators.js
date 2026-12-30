import { api } from './session'
import { useResource } from './resource'

// 계정 성장 분석(요청서 6, CRG-F2·F3) API. 계약은 docs/design/creator-growth-pipeline.md 5장.
// 열 이름은 tmi_admin.creator_weekly, creator_reviews와 같다. 화면에서는 '계정'이라 부른다.

/**
 * @typedef {'consistency'|'engagement_change'|'follower_net'} CreatorSort
 *
 * @typedef {object} CreatorWeek creator_weekly 한 행(계정 한 명의 한 주)
 * @property {string} week_start KST 월요일 YYYY-MM-DD
 * @property {number} author_id
 * @property {number} post_count
 * @property {number} hidden_post_count
 * @property {number} received_exposure_count
 * @property {number} received_view_count
 * @property {number} viewer_count
 * @property {number} received_like_count
 * @property {number} received_bookmark_count
 * @property {number} received_comment_count
 * @property {number} received_follow_count
 * @property {number|null} lost_follower_count db_daily 전 주는 NULL
 * @property {number|null} follower_count
 * @property {number|null} engagement_rate 노출 100 미만이면 NULL
 * @property {number|null} engagement_change_ratio
 * @property {number} engagement_up_streak_weeks
 * @property {number} active_week_count_8w
 * @property {number} history_week_count
 * @property {number|null} sanction_count 조치 사본이 없으면 NULL
 * @property {boolean} is_suspended
 * @property {boolean} is_virtual 참고용. 거르지 않음
 * @property {boolean} is_final
 * @property {string} computed_at
 * @property {string} [author_handle] 화면 표시용(계약 미정, tmi.users에서 붙임)
 * @property {string} [author_nickname]
 *
 * @typedef {object} CreatorReview creator_reviews 한 행. 추가만 하고 마지막 행이 현재 결정
 * @property {number} id
 * @property {string} week_start
 * @property {number} author_id
 * @property {'approved'|'held'} decision
 * @property {string|null} note 500자
 * @property {number} reviewer_id
 * @property {string} idempotency_key
 * @property {string} created_at
 *
 * @typedef {object} CreatorList GET /api/admin/creators
 * @property {string} week_start
 * @property {boolean} is_final
 * @property {string|null} metric_version
 * @property {{checks:{check_id:string,severity:string}[]}|null} quality_warning
 * @property {string|null} computed_at 그 주를 적재한 시각. NULL이면 미집계
 * @property {{author_count:number,candidate_count:number}} [summary]
 * @property {CreatorWeek[]} items
 * @property {string|null} next_cursor
 *
 * @typedef {object} CreatorDetail GET /api/admin/creators/{author_id}
 * @property {number} author_id
 * @property {string} [author_handle]
 * @property {string} [author_nickname]
 * @property {string|null} metric_version
 * @property {CreatorWeek[]} weeks week_start 오름차순. 활동이 없던 주는 행이 없음(CRG-D1)
 */

// 운영 빌드에서는 import.meta.env.DEV가 false로 바뀌어 모의 모듈이 번들에서 빠진다.
export const mocked = import.meta.env.DEV && import.meta.env.VITE_CREATOR_MOCK === '1'
async function request(path, options) {
  if (mocked) return (await import('./creatorsMock')).mockApi(path, options)
  return api(path, options)
}

// DECIMAL은 서버에 따라 문자열로 올 수 있어 숫자로 맞춘다.
const decimals = ['engagement_rate', 'engagement_change_ratio']
export function normalizeWeek(row) {
  const out = { ...row }
  for (const key of decimals) out[key] = row[key] == null ? null : Number(row[key])
  return out
}

/** @returns {string} */
export function listPath({ week, sort = 'consistency', minActiveWeeks = 0, hideSanctioned = false, limit = 20, cursor = '' }) {
  if (!week) return ''
  const params = new URLSearchParams({ week, sort, limit: String(limit) })
  if (minActiveWeeks) params.set('min_active_weeks', String(minActiveWeeks))
  if (hideSanctioned) params.set('hide_sanctioned', 'true')
  if (cursor) params.set('cursor', cursor)
  return 'admin/creators?' + params
}

export const detailPath = (authorId, weeks = 12) =>
  authorId ? 'admin/creators/' + encodeURIComponent(authorId) + '?weeks=' + weeks : ''
export const reviewsPath = week => week ? 'admin/creators/reviews?' + new URLSearchParams({ week }) : ''

const normalized = fetcher => async (path, options) => {
  const data = await fetcher(path, options)
  if (data?.items && path.startsWith('admin/creators?')) data.items = data.items.map(normalizeWeek)
  if (data?.weeks) data.weeks = data.weeks.map(normalizeWeek)
  return data
}

export const useCreators = path => useResource(path, undefined, normalized(request))
export const useCreator = path => useResource(path, undefined, normalized(request))
export const useCreatorReviews = path => useResource(path, undefined, request)

/**
 * 승인·보류를 남긴다(CRG-F3). 보상은 자동으로 하지 않는다. 같은 key로 다시 보내면 서버가 한 번만 기록한다.
 * @param {number} authorId
 * @param {{week_start:string, decision:'approved'|'held', note:string}} body
 * @param {string} key Idempotency-Key(36자 UUID)
 * @returns {Promise<CreatorReview>}
 */
export function reviewCreator(authorId, body, key) {
  return request('admin/creators/' + encodeURIComponent(authorId) + '/reviews', { method: 'POST', body, key })
}

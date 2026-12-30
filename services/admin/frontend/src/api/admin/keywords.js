import { api } from './session'

export const keywordStatuses = ['pending', 'approved', 'rejected', 'excluded']

export function reviewKeyword(item, status, reason) {
  return api(`admin/search-keywords/${item.id}`, {
    method: 'PATCH',
    body: {
      review_status: status,
      expected_status: item.review_status,
      expected_reviewed_at: item.reviewed_at,
      reason: reason.trim(),
    },
  })
}

import { api } from './session'
import { useResource } from './resource'

export function useTopics(day, analytics) {
  return useResource(() => {
    if (!day.value) return ''
    const path = analytics.value ? 'gaps' : 'topics'
    return 'admin/trends/' + path + '?' + new URLSearchParams({day: day.value, limit: 100})
  })
}

export function reviewTopic(item, status, reason) {
  return api('admin/trends/topics/' + item.id, {
    method: 'PATCH',
    body: {
      review_status: status, reason: reason.trim(),
      expected_status: item.review_status, expected_reviewed_at: item.reviewed_at,
      expected_computed_at: item.computed_at,
    },
  })
}

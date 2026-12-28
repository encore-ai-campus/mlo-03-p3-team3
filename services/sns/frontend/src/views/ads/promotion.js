export const HEADLINE_MAX = 40
export const BODY_MAX = 200
export const DAYS = [3, 7, 14, 30]

export const STATES = {
  in_review: { label: '검토 중', tone: 'wait', text: '승인되면 광고 관리에서 시작할 수 있어요.' },
  rejected: { label: '승인되지 않음', tone: 'no', text: '' },
  ready: { label: '시작 전', tone: 'wait', text: '승인됐어요. 광고 관리에서 시작하세요.' },
  active: { label: '진행 중', tone: 'on', text: '다른 사람의 피드에 나가고 있어요.' },
  paused: { label: '멈춤', tone: 'wait', text: '광고 관리에서 다시 시작할 수 있어요.' },
  ended: { label: '끝남', tone: 'end', text: '' },
}

// 지금 홍보하는 글은 다시 고를 수 없다. 글 번호와 이유를 준다.
export function blockedPosts(items) {
  return new Map(items
    .filter(item => item.post_id && !['rejected', 'ended'].includes(item.state))
    .map(item => [item.post_id, STATES[item.state].label]))
}

export function draftFrom(post, before) {
  return {
    headline: before?.headline ?? post.title.slice(0, HEADLINE_MAX),
    body: before?.body ?? post.content.trim().slice(0, BODY_MAX).trim(),
    audience: 'all',
    days: before?.days ?? 7,
  }
}

export function adsSite(host = location.hostname, configured = import.meta.env.VITE_ADS_URL) {
  return configured || 'https://ads.' + host.replace(/^www\./, '')
}

// 알림을 오늘·이번 주·이번 달·이전으로 묶는다(handoff U20). 날짜 경계는 브라우저 시간대 기준이다.
const DAY = 86400000

export function groupAlerts(items, now = new Date()) {
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const groups = [
    { label: '오늘', items: [] },
    { label: '이번 주', items: [] },
    { label: '이번 달', items: [] },
    { label: '이전', items: [] },
  ]
  for (const item of items) {
    const at = new Date(item.created_at).getTime()
    const index = at >= today ? 0 : at >= today - 6 * DAY ? 1 : at >= today - 29 * DAY ? 2 : 3
    groups[index].items.push(item)
  }
  return groups.filter(group => group.items.length)
}

// 이미 팔로우한 사람의 팔로우 알림은 더 할 일이 없으므로 읽은 것으로 바꿀 알림 번호를 고른다.
export function settledFollows(items, followed) {
  return items.filter(item => !item.read && item.type === 'follow' && followed.has(item.actor?.handle))
    .map(item => item.id)
}

const TEXT = {
  like: '회원님의 게시물을 좋아합니다.',
  comment: '회원님의 게시물에 댓글을 남겼어요.',
  mention: '회원님을 언급했어요.',
  reply: '회원님의 댓글에 답글을 남겼어요.',
  repost: '회원님의 게시물을 리포스트했어요.',
  follow: '회원님을 팔로우하기 시작했어요.',
  invite: '그룹 대화에 초대했어요.',
  moderation: '운영 조치 안내가 있어요.',
}

export function alertText(item) {
  // 팔로우 알림은 사람마다 하나다. 수가 늘어도 같은 사람이 다시 팔로우한 것이다.
  const others = item.type !== 'follow' && item.group_count > 1 ? ` 외 ${item.group_count - 1}명` : ''
  return { who: item.actor ? item.actor.handle + '님' + others : '', text: TEXT[item.type] || '새 알림이 있어요.' }
}

export function alertLink(item) {
  if (item.target_type === 'post') return '#/post/' + item.target_id
  if (item.target_type === 'room') return '#/messages/room-' + item.target_id
  if (item.target_type === 'action') return '#/settings/actions'
  return item.actor ? '#/profile/' + item.actor.handle : '#/home'
}

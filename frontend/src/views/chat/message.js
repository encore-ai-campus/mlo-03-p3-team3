// 메시지 옆 메뉴와 공감에 쓰는 규칙. 서버가 받는 공감 종류는 backend chat/schemas.py의 ReactionKind와 같다.
export const REACTIONS = {
  heart: { symbol: '❤️', label: '하트' },
  laugh: { symbol: '😂', label: '웃음' },
  wow: { symbol: '😮', label: '놀람' },
  sad: { symbol: '😢', label: '슬픔' },
  like: { symbol: '👍', label: '좋아요' },
}

export function messageActions(message, mine) {
  if (message.message_type === 'deleted') return []
  return [
    message.body && { id: 'copy', label: '복사', icon: 'copy' },
    mine && message.message_type === 'text' && { id: 'edit', label: '수정', icon: 'compose' },
    mine && { id: 'unsend', label: '전송 취소', icon: 'unsend' },
  ].filter(Boolean)
}

export function sentAt(iso) {
  const date = new Date(iso)
  const weekday = date.toLocaleDateString('ko-KR', { weekday: 'short' })
  return `(${weekday}) ${date.toLocaleTimeString('ko-KR', { hour: 'numeric', minute: '2-digit' })}`
}

// 메시지 옆 메뉴와 공감에 쓰는 규칙. 서버가 받는 공감 종류는 backend chat/schemas.py의 ReactionKind와 같다.
export const REACTIONS = {
  heart: { symbol: '❤️', label: '하트' },
  laugh: { symbol: '😂', label: '웃음' },
  wow: { symbol: '😮', label: '놀람' },
  sad: { symbol: '😢', label: '슬픔' },
  angry: { symbol: '😡', label: '화남' },
  like: { symbol: '👍', label: '좋아요' },
  question: { symbol: '❓', label: '물음표' },
}

export const stickers = [
  { symbol: '❤️', label: '하트' },
  { symbol: '👍', label: '좋아요' },
  { symbol: '👏', label: '박수' },
  { symbol: '😂', label: '웃음' },
  { symbol: '😮', label: '놀람' },
  { symbol: '🎉', label: '축하' },
  { symbol: '❓', label: '물음표' },
]

export const stickerLabel = message => message.message_type === 'text'
  ? stickers.find(({ symbol }) => symbol === message.body)?.label
  : undefined

export function messageActions(message, mine) {
  if (message.message_type === 'deleted') return []
  return [
    message.body && { id: 'copy', label: '복사', icon: 'copy' },
    mine && message.message_type === 'text' && { id: 'edit', label: '수정', icon: 'compose' },
    mine && { id: 'unsend', label: '전송 취소', icon: 'unsend' },
  ].filter(Boolean)
}

const KINDS = { image: '사진', video: '동영상', post_share: '게시물' }

// 답장할 메시지나 답장에 붙은 원본을 한 줄로 보여 줄 때 쓴다.
export function replyText(message) {
  if (message.message_type === 'deleted') return '전송을 취소한 메시지예요.'
  if (message.message_type === 'hidden') return '볼 수 없는 메시지예요.'
  return [KINDS[message.message_type], message.body].filter(Boolean).join(' · ')
}

export function sentAt(iso) {
  const date = new Date(iso)
  const weekday = date.toLocaleDateString('ko-KR', { weekday: 'short' })
  return `(${weekday}) ${date.toLocaleTimeString('ko-KR', { hour: 'numeric', minute: '2-digit' })}`
}

// 서버가 남기는 그룹 대화 안내. backend chat/service.py의 NOTICE_TYPES와 같다.
export const isNotice = message => ['invited', 'joined', 'left'].includes(message.message_type)

const GAP = 60 * 60 * 1000
const dayStart = value => new Date(value).setHours(0, 0, 0, 0)

// 앞 메시지와 날짜가 다르거나 한 시간 넘게 벌어졌으면 사이에 시각을 보여 준다.
export function needsStamp(before, iso) {
  return !before || dayStart(before) !== dayStart(iso) || new Date(iso) - new Date(before) >= GAP
}

// 같은 사람이 이어서 보냈으면 한 묶음으로 붙여 보여 준다. 프로필 사진은 묶음 끝에 한 번만 둔다.
export function sameTurn(before, item) {
  return !!before?.sender && before.sender.handle === item?.sender?.handle
    && !isNotice(before) && !isNotice(item) && !needsStamp(before.created_at, item.created_at)
}

export function stamp(iso, now = new Date()) {
  const date = new Date(iso)
  const time = date.toLocaleTimeString('ko-KR', { hour: 'numeric', minute: '2-digit' })
  const days = Math.round((dayStart(now) - dayStart(date)) / (24 * GAP))
  if (days <= 0) return time
  if (days < 7) return sentAt(iso)
  const year = date.getFullYear() === now.getFullYear() ? undefined : 'numeric'
  return `${date.toLocaleDateString('ko-KR', { year, month: 'long', day: 'numeric' })} ${time}`
}

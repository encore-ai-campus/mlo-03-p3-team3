// 사용자 서비스 API (docs/design/api-spec-user.md). 오류는 api()가 Error(status, detail)로 던진다.
import { api } from './session'

const query = params => {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') search.set(key, value)
  }
  const text = search.toString()
  return text ? '?' + text : ''
}
const name = value => encodeURIComponent(value)

export const auth = {
  me: () => api('auth/me'),
  login: (email, password) => api('auth/login', { method: 'POST', body: { email, password } }),
  signup: body => api('auth/signup', { method: 'POST', body }),
  logout: () => api('auth/logout', { method: 'POST' }),
  changePassword: (current, next) =>
    api('me/password', { method: 'PATCH', body: { current_password: current, new_password: next } }),
  withdraw: () => api('me', { method: 'DELETE' }),
}

const reaction = (on, impression_id) => on
  ? { method: 'PUT', ...impression_id && { body: { impression_id } } }
  : { method: 'DELETE' }
// 저장하는 중에 글을 열면 누르기 전 값을 읽을 수 있어, 보낸 반응이 끝난 뒤에 읽는다.
const sending = new Set()
function react(path, on, impression_id) {
  const sent = api(path, reaction(on, impression_id))
  sending.add(sent)
  sent.catch(() => {}).finally(() => sending.delete(sent))
  return sent
}

export const posts = {
  // 광고를 받는 순간 노출로 세므로, 광고를 그리는 화면만 ads를 켠다.
  feed: (tab, cursor, ads) => api('feed' + query({ tab, cursor, ads: ads || undefined })),
  newCount: (tab, sinceId) => api('feed/new-count' + query({ tab, since_id: sinceId })),
  get: async id => {
    while (sending.size) await Promise.allSettled(sending)
    return api('posts/' + id)
  },
  create: body => api('posts', { method: 'POST', body }),
  update: (id, body) => api('posts/' + id, { method: 'PATCH', body }),
  remove: id => api('posts/' + id, { method: 'DELETE' }),
  // impression_id는 반응한 글이 지금 보이는 노출의 번호다. 재지 않는 화면에는 없다.
  like: (id, on, impression_id) => react(`posts/${id}/like`, on, impression_id),
  bookmark: (id, on, impression_id) => react(`posts/${id}/bookmark`, on, impression_id),
  repost: (id, on, impression_id) => react(`posts/${id}/repost`, on, impression_id),
  // 관심 없음. 내 추천에서만 빠진다.
  hide: (id, on, impression_id) => api(`posts/${id}/hide`, reaction(on, impression_id)),
  bookmarks: cursor => api('me/bookmarks' + query({ cursor })),
  byTag: (tag, cursor) => api(`tags/${name(tag)}/posts` + query({ cursor })),
  byUser: (handle, cursor) => api(`users/${name(handle)}/posts` + query({ cursor })),
  repostsBy: (handle, cursor) => api(`users/${name(handle)}/reposts` + query({ cursor })),
  comments: (id, cursor) => api(`posts/${id}/comments` + query({ cursor })),
  // replyTo는 '답글 달기'를 누른 댓글이나 답글의 id. 서버가 원댓글 아래에 붙인다.
  comment: (id, content, replyTo, impression_id) => api(`posts/${id}/comments`, {
    method: 'POST', body: { content, ...replyTo && { reply_to_id: replyTo }, ...impression_id && { impression_id } },
  }),
  replies: (id, cursor) => api(`comments/${id}/replies` + query({ cursor })),
  editComment: (id, content) => api('comments/' + id, { method: 'PATCH', body: { content } }),
  removeComment: id => api('comments/' + id, { method: 'DELETE' }),
}

export const people = {
  profile: handle => api('users/' + name(handle)),
  updateProfile: body => api('me/profile', { method: 'PATCH', body }),
  follow: (handle, on) => api(`users/${name(handle)}/follow`, { method: on ? 'PUT' : 'DELETE' }),
  block: (handle, on) => api(`users/${name(handle)}/block`, { method: on ? 'PUT' : 'DELETE' }),
  followers: (handle, cursor) => api(`users/${name(handle)}/followers` + query({ cursor })),
  following: (handle, cursor) => api(`users/${name(handle)}/following` + query({ cursor })),
  blocks: cursor => api('me/blocks' + query({ cursor })),
}

// 커서 목록을 끝까지(최대 pages쪽) 모은다. 맞팔로우 추천·팔로우 상태 확인처럼 전체 집합이 필요한 곳에서 쓴다.
export async function collectPages(load, pages = 5) {
  const items = []
  let cursor
  for (let i = 0; i < pages; i++) {
    const page = await load(cursor)
    items.push(...page.items)
    cursor = page.next_cursor
    if (!cursor) break
  }
  return items
}

export const discovery = {
  search: (q, scope = 'all', cursor, sort, headers) => api('search' + query({ q, scope, cursor, sort }), { headers }),
  autocomplete: (q, signal) => api('search/autocomplete', {
    headers: { 'X-Search-Prefix': encodeURIComponent(q) }, signal,
  }),
  // @ 자동 완성과 채팅 상대 찾기는 통합 검색 횟수와 분리한다.
  suggestPeople: async (q, limit = 6) => (await api('search' + query({ q, scope: 'users', suggest: true, limit }))).items,
  trendingTags: () => api('trends/tags'),
  interestTags: () => api('me/interest-tags'),
  notifications: cursor => api('me/notifications' + query({ cursor })),
  readNotifications: body => api('me/notifications/read', { method: 'POST', body }),
  notificationSettings: () => api('me/notification-settings'),
  saveNotificationSettings: body => api('me/notification-settings', { method: 'PUT', body }),
}

export const chat = {
  rooms: () => api('rooms'),
  room: id => api('rooms/' + id),
  open: handles => api('rooms', { method: 'POST', body: { kind: 'direct', handles } }),
  group: (title, handles) => api('rooms', { method: 'POST', body: { kind: 'group', title, handles } }),
  invite: (id, handles) => api(`rooms/${id}/invites`, { method: 'POST', body: { handles } }),
  accept: id => api(`rooms/${id}/accept`, { method: 'POST' }),
  leave: id => api(`rooms/${id}/leave`, { method: 'POST' }),
  deleteRoom: id => api(`rooms/${id}`, { method: 'DELETE' }),
  messages: (id, params = {}) => api(`rooms/${id}/messages` + query(params)),
  send: (id, body) => api(`rooms/${id}/messages`, { method: 'POST', body }),
  sendAttachment(id, file, caption, requestId, replyTo) {
    const body = new FormData()
    body.append('file', file)
    body.append('body', caption)
    body.append('client_request_id', requestId)
    if (replyTo) body.append('reply_to_id', replyTo)
    return api(`rooms/${id}/messages/attachment`, { method: 'POST', body })
  },
  attachmentUrl: (id, messageId) => `/api/rooms/${id}/messages/${messageId}/attachment`,
  editMessage: (id, messageId, body) => api(`rooms/${id}/messages/${messageId}`, { method: 'PATCH', body: { body } }),
  deleteMessage: (id, messageId) => api(`rooms/${id}/messages/${messageId}`, { method: 'DELETE' }),
  setReaction: (id, messageId, reaction) => api(`rooms/${id}/messages/${messageId}/reaction`, { method: 'PUT', body: { reaction } }),
  clearReaction: (id, messageId) => api(`rooms/${id}/messages/${messageId}/reaction`, { method: 'DELETE' }),
  read: (id, seq) => api(`rooms/${id}/read`, { method: 'POST', body: { seq } }),
  socketUrl: id => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/ws/rooms/${id}`,
}

export const safety = {
  report: body => api('reports', { method: 'POST', body }),
  myReports: cursor => api('me/reports' + query({ cursor })),
  myActions: cursor => api('me/moderation' + query({ cursor })),
  appeal: (actionId, reason) => api('appeals', { method: 'POST', body: { action_id: actionId, reason } }),
  myAppeals: cursor => api('me/appeals' + query({ cursor })),
}

// 사진은 multipart라 JSON 공용 함수(api)를 쓰지 않는다. 계약은 api-spec-user.md §2 POST /api/media.
export const media = {
  async upload(file, purpose = 'post') {
    const form = new FormData()
    form.append('file', file)
    const path = purpose === 'profile' ? '/api/media?purpose=profile' : '/api/media'
    const response = await fetch(path, { method: 'POST', credentials: 'same-origin', body: form })
    const data = await response.json().catch(() => null)
    if (!response.ok) {
      const error = new Error(typeof data?.detail === 'string' ? data.detail : '사진을 올리지 못했어요.')
      error.status = response.status
      throw error
    }
    return data
  },
  remove: id => api('media/' + id, { method: 'DELETE' }),
}

// 피드에 나온 광고를 숨기거나 이유를 본다. 광고 만들기와 관리는 광고주 사이트가 맡는다.
export const ads = {
  hide: (id, on) => api(`ads/${id}/hide`, { method: on ? 'PUT' : 'DELETE' }),
  why: token => api('ads/why' + query({ token })),
}

export const REPORT_REASONS = [
  ['spam', '스팸'], ['abuse', '괴롭힘 또는 비방'], ['hate', '혐오 표현'],
  ['sexual', '성적인 내용'], ['privacy', '개인정보 노출'], ['etc', '기타'],
]

// 핸들과 닉네임이 같으면 두 번 보이지 않게 닉네임 줄을 비운다.
export function otherName(user) {
  const nickname = user?.nickname?.trim() || ''
  return nickname && nickname !== user.handle ? nickname : ''
}

export function timeAgo(value) {
  if (!value) return ''
  const seconds = (Date.now() - new Date(value).getTime()) / 1000
  if (seconds < 60) return '방금'
  if (seconds < 3600) return Math.floor(seconds / 60) + '분'
  if (seconds < 86400) return Math.floor(seconds / 3600) + '시간'
  if (seconds < 86400 * 7) return Math.floor(seconds / 86400) + '일'
  return new Date(value).toLocaleDateString('ko-KR', { month: 'long', day: 'numeric' })
}

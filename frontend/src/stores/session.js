// 로그인한 회원과 화면 공용 상태. 서버 세션 쿠키(HttpOnly)가 원본이고 여기서는 화면용 사본만 둔다.
import { reactive } from 'vue'
import { auth, chat, discovery } from '../api/user'

export const session = reactive({ user: null, ready: false, unreadMessages: 0, unreadAlerts: 0 })

export async function loadSession() {
  try {
    session.user = await auth.me()
  } catch {
    session.user = null
  } finally {
    session.ready = true
  }
  if (session.user) refreshCounts()
}

export async function refreshCounts() {
  if (!session.user) return
  const [rooms, alerts] = await Promise.allSettled([chat.rooms(), discovery.notifications()])
  if (rooms.status === 'fulfilled') {
    session.unreadMessages = rooms.value.items.reduce((sum, room) => sum + room.unread_count, 0)
  }
  if (alerts.status === 'fulfilled') session.unreadAlerts = alerts.value.unread_count
}

export async function signOut() {
  try {
    await auth.logout()
  } finally {
    session.user = null
    session.unreadMessages = session.unreadAlerts = 0
  }
}

// 최근 검색은 개인 기기 기록이라 서버에 보내지 않고 이 브라우저에만 둔다.
const RECENT_KEY = 'tmi.recent-search.v1'
export function recentSearches() {
  try {
    const list = JSON.parse(localStorage.getItem(RECENT_KEY) || '[]')
    return Array.isArray(list) ? list.filter(item => typeof item === 'string') : []
  } catch {
    return []
  }
}
export function saveRecent(list) {
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, 8)))
  } catch {
    // 저장 공간이 없으면 기록 없이 계속한다.
  }
}
export function search(value) {
  const text = value.trim()
  if (!text) return
  saveRecent([text, ...recentSearches().filter(item => item !== text)])
  location.hash = '/search/' + encodeURIComponent(text)
}

// 로그인한 회원과 화면 공용 상태. 서버 세션 쿠키(HttpOnly)가 원본이고 여기서는 화면용 사본만 둔다.
import { reactive } from 'vue'
import { auth, chat, discovery } from '../api/user'
import { endVisit } from '../tracking'

export const session = reactive({ user: null, ready: false, offline: false, unreadMessages: 0, unreadAlerts: 0 })

export async function loadSession() {
  try {
    session.user = await auth.me()
    session.offline = false
  } catch (error) {
    session.user = null
    // 연결 문제를 로그아웃으로 보여 주지 않는다.
    session.offline = !error.status || error.status >= 500
  } finally {
    session.ready = true
  }
  if (session.user) refreshCounts()
}

// 알림을 끈 대화방. 서버에 저장할 자리가 없어 이 브라우저에 계정별로 둔다.
const muted = reactive({})
const mutedKey = () => 'tmi.muted-rooms.v1:' + session.user?.handle
function mutedRooms() {
  const key = mutedKey()
  if (!muted[key]) {
    let list = []
    try {
      list = JSON.parse(localStorage.getItem(key) || '[]')
    } catch {
      // 읽지 못하면 끈 대화방이 없는 것으로 본다.
    }
    muted[key] = Array.isArray(list) ? list : []
  }
  return muted[key]
}
export const isMuted = id => mutedRooms().includes(id)
export function muteRoom(id, on) {
  const list = mutedRooms().filter(item => item !== id)
  if (on) list.push(id)
  muted[mutedKey()] = list
  try {
    localStorage.setItem(mutedKey(), JSON.stringify(list))
  } catch {
    // 저장하지 못해도 이 화면에서는 꺼 둔다.
  }
}
export const countUnread = rooms => rooms.reduce((sum, room) => sum + (isMuted(room.id) ? 0 : room.unread_count), 0)

export async function refreshCounts() {
  if (!session.user) return
  const [rooms, alerts] = await Promise.allSettled([chat.rooms(), discovery.notifications()])
  if (rooms.status === 'fulfilled') {
    session.unreadMessages = countUnread(rooms.value.items)
  }
  if (alerts.status === 'fulfilled') session.unreadAlerts = alerts.value.unread_count
}

export async function signOut() {
  await endVisit()
  try {
    await auth.logout()
  } finally {
    session.user = null
    session.unreadMessages = session.unreadAlerts = 0
  }
}

// 최근 검색은 개인 기기 기록이라 서버에 보내지 않고 이 브라우저에만 둔다.
// 같은 브라우저에서 다른 계정으로 로그인해도 섞이지 않게 계정(handle)별 키에 저장한다.
const RECENT_KEY = 'tmi.recent-search.v2'
const LEGACY_RECENT_KEY = 'tmi.recent-search.v1'
const recentKey = () => session.user ? RECENT_KEY + ':' + session.user.handle : ''
export function recentSearches() {
  const key = recentKey()
  if (!key) return []
  try {
    // 예전 버전은 계정 구분 없이 저장했으므로 누구의 기록인지 알 수 없어 지운다.
    localStorage.removeItem?.(LEGACY_RECENT_KEY)
  } catch {
    // 지우지 못해도 이 계정의 기록은 계속 읽는다.
  }
  try {
    const list = JSON.parse(localStorage.getItem(key) || '[]')
    return Array.isArray(list) ? list.filter(item => typeof item === 'string') : []
  } catch {
    return []
  }
}
export function saveRecent(list) {
  const key = recentKey()
  if (!key) return
  try {
    localStorage.setItem(key, JSON.stringify(list.slice(0, 8)))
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

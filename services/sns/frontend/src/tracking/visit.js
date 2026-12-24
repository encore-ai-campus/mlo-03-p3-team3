import { VISIT_MS } from './config'

const KEY = 'tmi.visit.v1'

// 탭 하나의 이용 단위. 로그인 세션과 관계없고, 30분 동안 쓰지 않으면 새로 만든다.
export function createVisit(store = sessionStorage, now = () => Date.now(), uuid = () => crypto.randomUUID()) {
  let visit = null
  try {
    const saved = JSON.parse(store.getItem(KEY))
    if (typeof saved?.id === 'string' && saved.seen) visit = saved
  } catch {
    // 저장된 값을 읽지 못하면 새로 시작한다.
  }
  function current() {
    if (!visit || now() - visit.at > VISIT_MS) visit = { id: uuid(), seen: {} }
    visit.at = now()
    return visit
  }
  function save() {
    try {
      store.setItem(KEY, JSON.stringify(visit))
    } catch {
      // 저장하지 못해도 새로고침 전까지는 이어서 센다.
    }
  }
  return {
    id() {
      const { id } = current()
      save()
      return id
    },
    countView(postId) {
      const { seen } = current()
      seen[postId] = (seen[postId] || 0) + 1
      save()
      return seen[postId]
    },
    reset() {
      visit = null
      try {
        store.removeItem(KEY)
      } catch {
        // 지우지 못해도 이 탭에서는 새 단위를 쓴다.
      }
    },
  }
}

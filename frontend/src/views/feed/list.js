// 이어 붙일 때 이미 있는 항목은 뺀다. 스크롤하는 동안 새 글이 올라오면 경계의 글이 겹칠 수 있다.
export function appendNew(list, items) {
  const key = item => item.id ?? item.handle ?? item.name
  const seen = new Set(list.map(key))
  return [...list, ...items.filter(item => !seen.has(key(item)))]
}

// 서버는 개수를 100건까지만 센다. 넘은 범위는 counts_capped에 들어 있고 "100+"로 보여 준다.
export function countLabel(result, scope) {
  const counts = result?.counts || {}
  const names = scope === 'all' ? ['posts', 'users', 'tags'] : [scope]
  const total = names.reduce((sum, name) => sum + (counts[name] || 0), 0)
  return total + (names.some(name => result?.counts_capped?.includes(name)) ? '+' : '')
}

// 글이나 알림 창을 열었다가 돌아올 때 쓸 목록. 추천은 읽을 때마다 순서가 바뀌므로 다시 부르지 않고 되살린다.
// 같은 탭에서 계정을 바꾸면 쓰지 않도록 owner(handle)를 함께 확인한다.
const KEEP_MS = 10 * 60 * 1000
const saved = new Map()
let lastPage = ''

export function rememberFeed(page, state) {
  saved.set(page, { ...state, at: Date.now() })
}

export function enterPage(page, owner) {
  const state = lastPage === 'post' || lastPage === page ? saved.get(page) : null
  lastPage = page
  saved.delete(page)
  return state && state.owner === owner && Date.now() - state.at < KEEP_MS ? state : null
}

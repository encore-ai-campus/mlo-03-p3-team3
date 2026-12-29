// 게시물을 닫을 때(Esc·×·삭제·차단) 돌아갈 화면.
// 열기 전 주소를 그 게시물의 방문 기록(history.state)에 적어, 새로고침이나 뒤로 가기에도 맞는 화면을 찾는다.
const HOME = '#/home'
const pageOf = hash => hash.split('/')[1] || 'home'

let origin = history.state?.from || HOME
let returned = false
if (pageOf(location.hash) === 'post') history.replaceState({ from: origin }, '')

export const postOrigin = () => origin
// 게시물을 닫고 열기 전 화면으로 막 돌아왔는지. 보던 목록과 위치는 이때만 되살린다.
export const cameBack = () => returned

export function trackRoute(before, next) {
  const from = pageOf(before)
  const to = pageOf(next)
  returned = from === 'post' && (next || HOME) === origin
  if (to !== 'post' && to !== 'edit') return
  // 게시물에서 이어진 화면(수정 등)은 처음 열었던 곳을 그대로 쓴다. 다 쓴 글쓰기 화면으로는 돌아가지 않는다.
  if (from !== 'post' && from !== 'edit') {
    origin = ['create', 'login', 'signup'].includes(from) ? HOME : before || HOME
  }
  if (to !== 'post') return
  origin = history.state?.from || origin
  history.replaceState({ from: origin }, '')
}

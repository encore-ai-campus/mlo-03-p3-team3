import { nextTick, onBeforeUnmount } from 'vue'

let left = 0

// 화면을 옮길 때 App이 부른다. 맨 위로 올리기 전에 떠나는 화면의 위치를 적는다.
// 스크롤 이벤트로 적으면 스크롤 직후 글을 눌렀을 때 마지막 위치를 놓친다.
export function leavePlace() {
  left = window.scrollY
  window.scrollTo(0, 0)
}

// 되살린 화면은 보던 위치로 내리고, 떠날 때 remember(top)으로 위치를 넘긴다.
export function useKeepPlace(kept, remember) {
  if (kept) nextTick(() => window.scrollTo({ top: kept.top }))
  onBeforeUnmount(() => remember(left))
}

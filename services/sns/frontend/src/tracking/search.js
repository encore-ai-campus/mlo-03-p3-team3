import { tracking } from './index'

// 첫 요청만 문맥 헤더를 생략한다. 토큰이 없는 후속 조회도 새 검색으로 세지 않는다.
export function searchHeaders(context) {
  const headers = {}
  if (context !== undefined) headers['X-Search-Context'] = context || '-'
  try {
    const visit = tracking()?.visit.id()
    if (visit) headers['X-Search-Visit'] = visit
  } catch {
    // 저장소 접근이 막혀도 검색은 계속한다.
  }
  return headers
}

// 다음 쪽과 합치기 전에 각 결과에 해당하는 토큰을 붙인다.
export function bindResults(page) {
  if (!page.tracking) return
  const groups = page.sections || { [page.scope]: page.items }
  for (const [scope, items] of Object.entries(groups)) {
    items.forEach((item, index) => { item.searchToken = page.tracking[scope]?.[index] })
  }
}

export function trackResult(item, searchId) {
  if (searchId) {
    // 뒤로 가기와 새 제출을 구분한다. 서명과 검색어는 방문 기록에 추가하지 않는다.
    try {
      history.replaceState({ ...history.state, searchId }, '')
    } catch {
      // 방문 기록 쓰기가 제한된 경우에도 클릭은 수집한다.
    }
  }
  if (!item.searchToken) return
  try {
    tracking()?.queue.push('search.result_clicked', { result_token: item.searchToken })
  } catch {
    // 수집 실패로 결과 이동을 막지 않는다.
  }
}

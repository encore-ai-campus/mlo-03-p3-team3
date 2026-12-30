// 이어 붙일 때 이미 있는 항목은 뺀다. 스크롤하는 동안 새 글이 올라오면 경계의 글이 겹칠 수 있다.
export function appendNew(list, items) {
  const key = item => item.id ?? item.handle ?? item.name
  const seen = new Set(list.map(key))
  return [...list, ...items.filter(item => !seen.has(key(item)))]
}

// 광고마다 바로 앞에 올 글을 정한다. 그 글이 이미 위쪽 목록에 있으면 자리가 없으므로 뺀다.
export function placeAds(list, page) {
  const seen = new Set(list.map(item => item.id))
  return (page.ads || []).flatMap(ad => {
    const before = page.items[ad.slot_index - 2]
    return before && !seen.has(before.id) ? [{ ...ad, after: before.id }] : []
  })
}

// 외부 주소 광고의 유형별 버튼 글자. 광고주 사이트의 campaign.js와 같아야 한다.
const LINK_LABELS = { shop: '구매하러 가기', recruit: '지원하기', event: '신청하기' }

export function adLink({ type, handle, post_id, url, link_type }, headline) {
  const simulated = new Set([
    '목이 편한 하프넥 니트', '날짜를 비워 둔 새해 노트', '저녁에 마셔도 되는 커피',
    '1분 뛰고 2분 걷는 모임', '과제 없는 신입 개발자 채용', '서랍 속 필름, 이제 맡겨 보세요',
    '점심 먹고 떠나는 반나절 여행', '처음 잡는 붓, 두 시간이면 한 장', '재료가 세 가지뿐인 간식',
    '밥만 하면 되는 저녁', '햇빛이 적은 집에도 식물을', '퇴근하고 20분, 너구리 우체국',
    '오늘은 서랍 한 칸만', '데이터 엔지니어 인턴을 찾습니다', '영화 보고 바로 헤어지지 않는 모임',
  ])
  if (type === 'url' && simulated.has(headline)) {
    return { href: '/?demo-ad=' + handle, label: '시연용 가상 광고', demo: true }
  }
  if (type === 'url') return { href: url, label: LINK_LABELS[link_type] ?? '자세히 보기', target: '_blank', rel: 'noopener noreferrer' }
  return type === 'post' ? { href: '#/post/' + post_id, label: '게시물 보기' } : { href: '#/profile/' + handle, label: '프로필 보기' }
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

const expired = state => Date.now() - state.at >= KEEP_MS

export function rememberFeed(page, state) {
  for (const [key, old] of saved) if (expired(old)) saved.delete(key)
  saved.set(page, { ...state, at: Date.now() })
}

export function recall(page, owner) {
  const state = saved.get(page)
  saved.delete(page)
  return state && state.owner === owner && !expired(state) ? state : null
}

export function enterPage(page, owner) {
  const state = recall(page, owner)
  const back = lastPage === 'post' || lastPage === page
  lastPage = page
  return back ? state : null
}

// 상세에서 글을 지우면 보관한 목록에서도 뺀다. 검색 결과는 개수까지 바뀌므로 다시 찾는다.
export function forgetPost(id) {
  for (const [key, state] of saved) {
    if (state.result) saved.delete(key)
    else state.list = state.list.filter(item => item.id !== id)
  }
}

export function forgetFeeds() {
  saved.clear()
}

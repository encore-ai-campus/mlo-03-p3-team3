import { effectScope, watch } from 'vue'

// 이어 붙일 때 이미 있는 항목은 뺀다. 스크롤하는 동안 새 글이 올라오면 경계의 글이 겹칠 수 있다.
export function appendNew(list, items) {
  const key = item => item.id ?? item.handle ?? item.name
  const seen = new Set(list.map(key))
  return [...list, ...items.filter(item => !seen.has(key(item)))]
}

// 추천 글에 달린 내 관심 태그 하나. 관심이 큰 순서로 온 목록에서 먼저 맞는 것을 쓴다.
export function interestOf(item, interests) {
  return interests.find(tag => item.tags?.includes(tag.name))?.name || ''
}

// 광고마다 바로 앞에 올 글을 정한다. 그 글이 이미 위쪽 목록에 있으면 자리가 없으므로 뺀다.
export function placeAds(list, page) {
  const seen = new Set(list.map(item => item.id))
  return (page.ads || []).flatMap(ad => {
    const before = page.items[ad.slot_index - 2]
    return before && !seen.has(before.id) ? [{ ...ad, after: before.id }] : []
  })
}

const LINK_LABELS = { shop: '구매하러 가기', recruit: '지원하기', event: '신청하기' }

// 광고주가 등록한 주소는 새 탭으로 연다.
export function adLink({ type, handle, post_id, url, link_type }) {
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

// 상세에서 누른 좋아요, 댓글, 저장, 리포스트를 보관한 목록의 같은 글에도 적는다.
// 상세를 닫은 뒤에 저장이 실패해 되돌릴 수도 있어, 화면이 사라져도 계속 지켜본다.
const REACTIONS = ['liked_by_me', 'like_count', 'comment_count', 'bookmarked_by_me', 'reposted_by_me', 'repost_count']

export function shareReactions(post) {
  const copies = [...saved.values()].flatMap(({ list = [], ads = [], result }) =>
    [...list, ...ads.map(ad => ad.post), ...result?.items || [], ...result?.sections?.posts || []])
    .filter(item => item?.id === post.id)
  effectScope(true).run(() => REACTIONS.forEach(name => watch(() => post[name], value => {
    for (const copy of copies) copy[name] = value
  }, { immediate: true, flush: 'sync' })))
}

export function forgetFeeds() {
  saved.clear()
}

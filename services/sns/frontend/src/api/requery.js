import { api } from './session'

// 원문을 URL·최근 검색이나 검색 기록에 남기지 않고 공개 후보만 받는다.
export const requeries = (phrase, signal) => api('search/reformulations', {
  headers: { 'X-Search-Prefix': encodeURIComponent(phrase) }, signal,
})

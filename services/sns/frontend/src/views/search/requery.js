import { ref, watch } from 'vue'
import { requeries } from '../../api/requery'
import { search } from '../../stores/session'

// 이어 받기나 불완전한 응답의 null과 정상 응답의 0을 구분한다.
export function confirmedEmpty(result, scope) {
  const names = scope === 'all' ? ['posts', 'users', 'tags'] : [scope]
  return names.every(name => result?.counts?.[name] === 0)
}

export function useRequeries(phrase) {
  const items = ref([])
  const selected = ref(false)
  watch(phrase, async (value, _, cleanup) => {
    items.value = []
    selected.value = false
    const current = value.normalize('NFKC').trim().toLowerCase().replace(/\s+/g, ' ')
    if (!current || current.startsWith('#')) return
    const request = new AbortController()
    cleanup(() => request.abort())
    try {
      const response = await requeries(value, request.signal)
      if (request.signal.aborted || !Array.isArray(response?.items)) return
      items.value = [...new Set(response.items.filter(word =>
        typeof word === 'string' && word.trim() && word !== current && !word.startsWith('#'),
      ))].slice(0, 3)
    } catch {
      // 제안이 없어도 관련 태그와 직접 검색은 계속 쓸 수 있다.
    }
  }, { immediate: true })

  function select(word) {
    if (selected.value || !items.value.includes(word)) return
    selected.value = true
    search(word)
  }
  return { items, selected, select }
}

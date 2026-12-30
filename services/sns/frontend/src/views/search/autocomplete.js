import { onScopeDispose, ref } from 'vue'
import { discovery } from '../../api/user'

export function useAutocomplete() {
  const items = ref([])
  const active = ref(-1)
  let timer
  let request

  function cancel() {
    clearTimeout(timer)
    request?.abort()
    items.value = []
    active.value = -1
  }
  onScopeDispose(cancel)

  function update(value, composing = false) {
    cancel()
    const prefix = value.trim()
    if (composing || !prefix) return
    timer = setTimeout(async () => {
      request = new AbortController()
      const { signal } = request
      try {
        const data = await discovery.autocomplete(prefix, signal)
        // 요청 취소가 늦어도 이전 응답으로 새 입력의 목록을 바꾸지 않는다.
        if (!signal.aborted && Array.isArray(data?.items)) items.value = data.items.filter(word => typeof word === 'string')
      } catch {
        // 후보 조회가 실패해도 입력 중인 검색어를 그대로 제출할 수 있다.
      }
    }, 220)
  }
  function move(step) {
    const size = items.value.length
    if (!size) return
    if (active.value === -1 && step < 0) active.value = size - 1
    else active.value = (active.value + step + size) % size
  }
  return { items, active, update, cancel, move }
}

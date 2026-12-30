import { computed, ref, watch } from 'vue'
import { corrections } from '../../api/corrections'
import { search } from '../../stores/session'

const normalize = word => word.normalize('NFKC').trim().toLowerCase().replace(/\s+/g, ' ')

// 사전 제안은 입력당 하나다. 행동 기반 후보가 늦게 도착해도 같은 단어는 한 번만 보인다.
export function useCorrection(phrase, reformulations) {
  const suggestion = ref(null)
  const checking = ref(false)
  let request
  const candidate = computed(() => {
    const item = suggestion.value
    if (!item || reformulations.value.some(word => normalize(word) === normalize(item.word))) return null
    return item
  })

  watch(phrase, async (value, _, cleanup) => {
    suggestion.value = null
    checking.value = false
    const word = normalize(value)
    if (!word || word.startsWith('#')) return
    request = new AbortController()
    const { signal } = request
    cleanup(() => request.abort())
    try {
      const item = (await corrections(value, signal))?.items?.[0]
      if (signal.aborted || !['typo', 'spacing', 'synonym'].includes(item?.kind)) return
      if (typeof item.word === 'string' && item.word.trim() && normalize(item.word) !== word) suggestion.value = item
    } catch {
      // 검색 결과와 직접 입력은 그대로 둔다.
    }
  }, { immediate: true })

  async function select() {
    const item = candidate.value
    if (!item || checking.value) return
    checking.value = true
    const { signal } = request
    try {
      // 표시 후 철회되거나 사전이 바뀐 제안을 자동으로 제출하지 않는다.
      const latest = (await corrections(phrase.value, signal))?.items?.[0]
      if (signal.aborted || candidate.value !== item) return
      if (latest?.word === item.word && latest.kind === item.kind) search(item.word)
      else suggestion.value = null
    } catch {
      if (!signal.aborted) suggestion.value = null
    } finally {
      if (!signal.aborted) checking.value = false
    }
  }
  return { candidate, checking, select }
}

import { onScopeDispose, ref, watch } from 'vue'
import { api } from './session'

// fetcher는 기본이 api다. 백엔드보다 먼저 만든 화면은 개발용 모의 응답을 넘길 수 있다.
// keep이 같은 값을 돌려주는 동안은 새 응답이 올 때까지 앞 자료를 남겨, 자동 갱신 때 화면이 깜박이지 않게 한다.
export function useResource(path, refreshVersion, fetcher = api, keep) {
  const data = ref(null)
  const error = ref('')
  const busy = ref(false)
  let request, kept
  async function reload() {
    request?.abort()
    request = new AbortController()
    const { signal } = request
    const key = keep?.()
    if (!keep || key !== kept) data.value = null
    kept = key
    error.value = ''
    const url=path()
    if (!url) { busy.value=false; data.value=null; return }
    busy.value = data.value === null
    try {
      const response = await fetcher(url, {signal})
      if (!signal.aborted) data.value = response
    } catch (err) {
      if (!signal.aborted) { error.value = err.message; data.value = null }
    } finally {
      if (!signal.aborted) busy.value = false
    }
  }
  watch(refreshVersion ? [path, refreshVersion] : path, reload, {immediate:true})
  onScopeDispose(() => request?.abort())
  return { data, error, busy, reload }
}

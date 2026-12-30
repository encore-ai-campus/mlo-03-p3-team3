import { onScopeDispose, ref, watch } from 'vue'
import { api } from './session'

// fetcher는 기본이 api다. 백엔드보다 먼저 만든 화면은 개발용 모의 응답을 넘길 수 있다.
export function useResource(path, refreshVersion, fetcher = api) {
  const data = ref(null)
  const error = ref('')
  const busy = ref(false)
  let request
  async function reload() {
    request?.abort()
    request = new AbortController()
    const { signal } = request
    data.value = null
    error.value = ''
    const url=path()
    if (!url) { busy.value=false; return }
    busy.value = true
    try {
      const response = await fetcher(url, {signal})
      if (!signal.aborted) data.value = response
    } catch (err) {
      if (!signal.aborted) error.value = err.message
    } finally {
      if (!signal.aborted) busy.value = false
    }
  }
  watch(refreshVersion ? [path, refreshVersion] : path, reload, {immediate:true})
  onScopeDispose(() => request?.abort())
  return { data, error, busy, reload }
}

import { onScopeDispose, ref, watch } from 'vue'
import { api } from './session'

export function useResource(path, refreshVersion) {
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
      const response = await api(url, {signal})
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

import { useResource } from './resource'
import { periodKey, query, searchQuery, refreshVersion } from './filters'

export function useReport(route, { refreshOnSameQuery = false } = {}) {
  const params = route === 'keywords' ? searchQuery : query
  const refresh = route === 'dashboard' || route === 'keywords' || refreshOnSameQuery
  return useResource(
    () => params.value ? 'admin/'+route+'?'+params.value : '',
    refresh ? refreshVersion : undefined, undefined,
    periodKey,
  )
}

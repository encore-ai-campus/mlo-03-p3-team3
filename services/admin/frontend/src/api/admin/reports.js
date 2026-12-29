import { useResource } from './resource'
import { query, refreshVersion } from './filters'

export const useReport = (route, { refreshOnSameQuery = false } = {}) => useResource(
  () => query.value ? 'admin/'+route+'?'+query.value : '',
  (route === 'dashboard' || refreshOnSameQuery) ? refreshVersion : undefined,
)

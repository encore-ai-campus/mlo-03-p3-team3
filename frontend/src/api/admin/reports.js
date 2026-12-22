import { useResource } from './resource'
import { query, refreshVersion } from './filters'

export const useReport = route => useResource(
  () => query.value ? 'admin/'+route+'?'+query.value : '',
  route === 'dashboard' ? refreshVersion : undefined,
)

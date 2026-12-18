import { useResource } from './resource'
import { query } from './filters'
export const useReport = route => useResource(()=>query.value ? 'admin/'+route+'?'+query.value : '')

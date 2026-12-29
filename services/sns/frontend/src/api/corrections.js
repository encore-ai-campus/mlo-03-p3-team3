import { api } from './session'

export function corrections(phrase, signal) {
  return api('search/corrections', {
    headers: { 'X-Search-Prefix': encodeURIComponent(phrase) },
    signal: AbortSignal.any([signal, AbortSignal.timeout(2000)]),
  })
}

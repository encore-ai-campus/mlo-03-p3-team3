const ranking = { 인기: 'popular', 급상승: 'rising', 신규: 'new' }

export function searchExport(query, tab, format) {
  if (!query || !ranking[tab] || !['csv', 'xlsx'].includes(format)) return ''
  const params = new URLSearchParams(query)
  params.set('ranking', ranking[tab])
  params.set('format', format)
  return '/api/admin/stats/search/export?' + params
}

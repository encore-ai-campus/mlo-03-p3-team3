import { expect, it } from 'vitest'
import { searchExport } from '../../src/api/admin/searchExport'

it('순위 탭과 비교·기간을 유지하고 CSV와 Excel을 구분한다', () => {
  const q = 'from=2026-12-28T15%3A00%3A00Z&compare=week_ago'
  for (const [tab, ranking] of [['인기','popular'],['신규','new'],['급상승','rising']]) {
    for (const format of ['csv', 'xlsx']) {
      expect(searchExport(q,tab,format)).toBe('/api/admin/stats/search/export?'+q+'&ranking='+ranking+'&format='+format)
    }
  }
  expect(searchExport('', '인기', 'csv')).toBe('')
})

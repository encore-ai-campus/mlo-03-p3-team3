import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { afterEach, expect, it, vi } from 'vitest'
import ActivityChart from '../../src/components/admin/ActivityChart.vue'
import ActivityGrid from '../../src/components/admin/ActivityGrid.vue'
import MetricCards from '../../src/components/admin/MetricCards.vue'

const render = (component, props) => renderToString(createSSRApp(component, props))
afterEach(() => {
  vi.unstubAllGlobals()
  vi.resetModules()
})

it('활동 집계가 하나도 없으면 빈 표 대신 안내를 보여 준다', async () => {
  const empty = await render(ActivityGrid, { rows: Array.from({ length: 7 }, () => Array(24).fill(null)) })
  expect(empty).toContain('아직 집계된 활동이 없습니다')
  expect(empty).not.toContain('<table')
  const counted = await render(ActivityGrid, { rows: [[3, null]] })
  expect(counted).toContain('<table')
  expect(counted).not.toContain('아직 집계된 활동이 없습니다')
})

it('활동 히트맵은 가장 많았던 요일과 시간을 범례에 적는다', async () => {
  const rows = Array.from({ length: 7 }, () => Array(24).fill(10))
  rows[5][21] = 1236
  const full = await render(ActivityGrid, { rows })
  expect(full).toContain('최대 1,236명, 토 21시')
  expect(full).toContain('data-tip="토요일 21시 · 1,236명"')
  expect(full).not.toContain('미집계')
  rows[0][0] = null
  expect(await render(ActivityGrid, { rows })).toContain('data-tip="월요일 0시 · 미집계"')
})

it('기록 없음 문구는 그려진 막대가 없을 때만 보여 준다', async () => {
  const note = '이 기간에 새 게시글 기록이 없습니다'
  const chart = rows => render(ActivityChart, { title: '게시글', empty: note, rows })
  expect(await chart([{ label: '2026-12-30 12', value: 0, previous: 0 }])).toContain(note)
  expect(await chart([{ label: '2026-12-30 12', value: 0, previous: 4 }])).not.toContain(note)
})

it('직전 기간보다 늘었는지 줄었는지 화살표로 알린다', async () => {
  const cards = await render(MetricCards, { items: [
    { name: '늘어남', value: 11, previous: 8 }, { name: '줄어듦', value: 0, previous: 2 },
    { name: '같음', value: 3, previous: 3 }, { name: '비교 불가', value: 5, previous: 0 }] })
  expect(cards.match(/▲/g)).toHaveLength(1)
  expect(cards.match(/▼/g)).toHaveLength(1)
  expect(cards).toContain('+37.5%')
})

it('고른 조회 기간을 탭에 적어 두고 다시 열 때 되살린다', async () => {
  const saved = new Map([['admin-period', JSON.stringify({ hours: 168 })]])
  vi.stubGlobal('sessionStorage', { getItem: key => saved.get(key) ?? null, setItem: (key, value) => saved.set(key, value) })
  const { filters, selectPeriod } = await import('../../src/api/admin/filters')
  expect(filters.hours).toBe(168)
  selectPeriod(720)
  await Promise.resolve()
  expect(JSON.parse(saved.get('admin-period')).hours).toBe(720)
})

it('알 수 없는 기간이 적혀 있으면 24시간으로 연다', async () => {
  vi.stubGlobal('sessionStorage', { getItem: () => JSON.stringify({ hours: 5 }), setItem: () => {} })
  const { filters } = await import('../../src/api/admin/filters')
  expect(filters.hours).toBe(24)
})

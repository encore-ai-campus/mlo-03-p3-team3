import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { describe, expect, it } from 'vitest'
import ActivityChart from '../../src/components/admin/ActivityChart.vue'
import { ago, axisLabel, axisMax } from '../../src/views/admin/numbers'

const draw = rows => renderToString(createSSRApp(ActivityChart, { title: '가입 추이', unit: '명', rows }))

describe('실시간 표시와 막대그래프', () => {
  it('지난 시간을 초, 분, 시간으로 바꾼다', () => {
    expect([ago(0), ago(59), ago(60), ago(3599), ago(7200), ago(-3)]).toEqual(['0초 전', '59초 전', '1분 전', '59분 전', '2시간 전', '0초 전'])
  })
  it('눈금은 둘로 나눠도 정수이고 가장 큰 값보다 작지 않다', () => {
    expect([0, 1, 3, 7, 11, 240].map(axisMax)).toEqual([2, 2, 4, 8, 20, 400])
  })
  it('가로축은 날짜가 바뀔 때만 날짜를 붙인다', () => {
    expect(axisLabel('2026-12-29 10')).toBe('12. 29. 10시')
    expect(axisLabel('2026-12-29 14', '2026-12-29 10')).toBe('14시')
    expect(axisLabel('2026-12-30 14:05', '2026-12-30 14:00')).toBe('14:05')
    expect(axisLabel('2026-12-30')).toBe('12. 30.')
  })
  it('현재와 직전 기간을 다른 막대로 그리고 0에는 막대를 그리지 않는다', async () => {
    const markup = await draw([{ label: '2026-12-30 09', value: 2, previous: 1 }, { label: '2026-12-30 10', value: 0, previous: 0 }])
    expect(markup.match(/class="now" style/g)).toHaveLength(1)
    expect(markup.match(/class="before" style/g)).toHaveLength(1)
    expect(markup).toContain('직전 기간')
  })
  it('비교 값이 없으면 비교 범례와 열을 만들지 않는다', async () => {
    const markup = await draw([{ label: '2026-12-30', value: 5 }])
    expect(markup).not.toContain('비교')
  })
})

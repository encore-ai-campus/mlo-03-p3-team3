import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { describe, expect, it } from 'vitest'
import ListPager from '../../src/components/admin/ListPager.vue'
import { pageCount, pageWindow, percent } from '../../src/views/admin/numbers'

const draw = props => renderToString(createSSRApp(ListPager, props))
const button = (markup, name) => markup.match(new RegExp(`<button[^>]*aria-label="${name}"[^>]*>`))[0]

describe('페이지 이동', () => {
  it('전체 페이지 수를 올림하고 결과가 없어도 1페이지로 센다', () => {
    expect([pageCount(0, 10), pageCount(10, 10), pageCount(11, 10)]).toEqual([1, 1, 2])
  })
  it('지금 페이지를 가운데에 두되 양 끝을 넘지 않는다', () => {
    expect(pageWindow(1, 12)).toEqual([1, 2, 3, 4, 5])
    expect(pageWindow(6, 12)).toEqual([4, 5, 6, 7, 8])
    expect(pageWindow(12, 12)).toEqual([8, 9, 10, 11, 12])
    expect(pageWindow(2, 3)).toEqual([1, 2, 3])
  })
  it('총 페이지를 보여 주고 끝에서는 더 갈 수 없는 버튼만 막는다', async () => {
    const markup = await draw({ modelValue: 3, total: 25, size: 10 })
    expect(markup).toContain('총 3페이지 중 3페이지, 전체 25건')
    expect(button(markup, '다음 페이지')).toContain('disabled')
    expect(button(markup, '맨 뒤 페이지')).toContain('disabled')
    expect(button(markup, '맨 앞 페이지')).not.toContain('disabled')
    expect(button(markup, '3페이지')).toContain('aria-current="page"')
  })
  it('한 페이지뿐이면 전체 건수만 알린다', async () => {
    const markup = await draw({ modelValue: 1, total: 3, size: 10 })
    expect(markup).toContain('전체 3건')
    expect(markup).not.toContain('페이지 중')
  })
  it('나눌 값이 없으면 비율을 만들지 않는다', () => {
    expect([percent(3, 200), percent(0, 200), percent(3, 0)]).toEqual([1.5, 0, null])
  })
})

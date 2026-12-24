import { expect,it } from 'vitest'
import {display,delta} from '../../src/views/admin/numbers'
it('관측된 0과 미집계, 비교 불가를 구별한다',()=>{
  expect(display(0)).toBe('0')
  expect(display(null)).toBe('—')
  expect(delta(5,0)).toBe('비교 불가')
  expect(delta(0,5)).toBe('-100%')
})

import { expect, it } from 'vitest'
import { POST_COLORS, postColorStyle } from '../../src/components/common/postColor'

it('저장한 색이 없거나 형식이 잘못되면 기본색을 쓴다', () => {
  const base = { background: '#f6efdf', color: '#563d24' }
  expect(postColorStyle(null)).toEqual(base)
  expect(postColorStyle(undefined)).toEqual(base)
  expect(postColorStyle('red;position:fixed')).toEqual(base)
})

it('준비된 색은 정해 둔 글자색을 쓴다', () => {
  for (const item of POST_COLORS) {
    expect(postColorStyle(item.value)).toEqual({ background: item.background, color: item.color })
  }
})

it('직접 고른 색은 밝기에 따라 글자색을 정한다', () => {
  expect(postColorStyle('#101010').color).toBe('#fff')
  expect(postColorStyle('#fefefe').color).toBe('#000')
})

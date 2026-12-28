import { expect, it } from 'vitest'
import { GROUPS, findSettings, labelOf } from '../../src/views/profile/settings'

const ids = groups => groups.flatMap(([, items]) => items.map(item => item.id))

it('검색어가 없으면 모든 설정을 묶음대로 보여 준다', () => {
  expect(findSettings(' ')).toEqual(GROUPS)
})
it('이름이나 비슷한 말로 설정을 찾고 빈 묶음은 뺀다', () => {
  expect(ids(findSettings('비밀 번호'))).toEqual(['password'])
  expect(findSettings('닉네임')).toHaveLength(1)
  expect(ids(findSettings('안전 센터'))).toEqual(['actions', 'reports'])
  expect(findSettings('스토리')).toEqual([])
})
it('없는 주소와 로그아웃은 설정 화면으로 열지 않는다', () => {
  expect(labelOf('profile')).toBe('프로필 편집')
  for (const id of ['logout', 'story', 'constructor', '']) expect(labelOf(id)).toBe('')
})

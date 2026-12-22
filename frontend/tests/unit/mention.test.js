import { expect, it } from 'vitest'
import { dropMention, splitMentions, swapMention } from '../../src/components/common/mention'
import { alertText } from '../../src/views/notifications/group'

const handles = text => splitMentions(text).filter(part => part.handle).map(part => part.handle)

it('본문에서 @아이디만 찾고 글자는 그대로 둔다', () => {
  expect(splitMentions('@minsu 맞아요 @jiwon_1!')).toEqual([
    { text: '@minsu', handle: 'minsu' }, { text: ' 맞아요 ' }, { text: '@jiwon_1', handle: 'jiwon_1' }, { text: '!' },
  ])
  expect(splitMentions('없음')).toEqual([{ text: '없음' }])
  expect(splitMentions(null)).toEqual([])
})

it('이메일, 규칙에 안 맞는 아이디는 링크로 만들지 않는다', () => {
  expect(handles('me@example.com a@minsu')).toEqual([])
  expect(handles('@ab @Minsu @' + 'a'.repeat(21))).toEqual([])
  expect(handles('안녕@minsu님')).toEqual(['minsu'])
})

it('답글 대상을 바꾸면 @아이디만 바뀌고 쓴 내용은 남는다', () => {
  expect(swapMention('', undefined, 'minsu')).toBe('@minsu ')
  expect(swapMention('@minsu 좋아요', 'minsu', 'jiwon')).toBe('@jiwon 좋아요')
  expect(swapMention('쓰던 글', undefined, 'jiwon')).toBe('@jiwon 쓰던 글')
})

it('답글을 취소하면 자동으로 넣은 @아이디만 뺀다', () => {
  expect(dropMention('@minsu 좋아요 @minsu', 'minsu')).toBe('좋아요 @minsu')
  expect(dropMention('@minsu2 좋아요', 'minsu')).toBe('@minsu2 좋아요')
  expect(dropMention('직접 지움', 'minsu')).toBe('직접 지움')
})

it('답글 알림 문구를 보여 준다', () => {
  expect(alertText({ type: 'reply', actor: { handle: 'minsu' }, group_count: 1 })).toEqual({
    who: 'minsu님', text: '회원님의 댓글에 답글을 남겼어요.',
  })
})

import { expect, it } from 'vitest'
import { dropReplyTag, swapReplyTag } from '../../src/components/common/reply'
import { alertText } from '../../src/views/notifications/group'

it('답글 대상을 바꾸면 @아이디만 바뀌고 쓴 내용은 남는다', () => {
  expect(swapReplyTag('', undefined, 'minsu')).toBe('@minsu ')
  expect(swapReplyTag('@minsu 좋아요', 'minsu', 'jiwon')).toBe('@jiwon 좋아요')
  expect(swapReplyTag('쓰던 글', undefined, 'jiwon')).toBe('@jiwon 쓰던 글')
})

it('답글을 취소하면 자동으로 넣은 @아이디만 뺀다', () => {
  expect(dropReplyTag('@minsu 좋아요 @minsu', 'minsu')).toBe('좋아요 @minsu')
  expect(dropReplyTag('@minsu2 좋아요', 'minsu')).toBe('@minsu2 좋아요')
  expect(dropReplyTag('직접 지움', 'minsu')).toBe('직접 지움')
})

it('답글 알림 문구를 보여 준다', () => {
  expect(alertText({ type: 'reply', actor: { handle: 'minsu' }, group_count: 1 })).toEqual({
    who: 'minsu님', text: '회원님의 댓글에 답글을 남겼어요.',
  })
})

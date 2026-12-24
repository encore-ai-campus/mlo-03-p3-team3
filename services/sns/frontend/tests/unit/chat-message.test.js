import { expect, it } from 'vitest'
import { REACTIONS, messageActions, replyText, sentAt } from '../../src/views/chat/message'

const ids = (message, mine) => messageActions(message, mine).map(action => action.id)

it('내 텍스트 메시지는 복사·수정·전송 취소를 할 수 있다', () => {
  expect(ids({ message_type: 'text', body: '안녕' }, true)).toEqual(['copy', 'edit', 'unsend'])
})

it('다른 사람의 메시지는 수정하거나 전송 취소할 수 없다', () => {
  expect(ids({ message_type: 'text', body: '안녕' }, false)).toEqual(['copy'])
  expect(ids({ message_type: 'image', body: '' }, false)).toEqual([])
})

it('글자가 없는 첨부와 공유 게시물은 복사와 수정을 보여 주지 않는다', () => {
  expect(ids({ message_type: 'image', body: '' }, true)).toEqual(['unsend'])
  expect(ids({ message_type: 'post_share', body: null }, true)).toEqual(['unsend'])
  expect(ids({ message_type: 'image', body: '설명' }, true)).toEqual(['copy', 'unsend'])
})

it('전송 취소한 메시지에는 메뉴가 없다', () => {
  expect(ids({ message_type: 'deleted', body: '삭제된 메시지예요.' }, true)).toEqual([])
})

it('공감은 서버가 받는 여섯 가지를 정해진 순서로 보여 준다', () => {
  expect(Object.keys(REACTIONS)).toEqual(['heart', 'laugh', 'wow', 'sad', 'angry', 'like'])
})

it('메뉴 위에 요일과 보낸 시각을 보여 준다', () => {
  expect(sentAt(new Date(2026, 11, 22, 21, 10).toISOString())).toBe('(화) 오후 9:10')
})

it('답장의 원본을 종류에 맞게 한 줄로 보여 준다', () => {
  expect(replyText({ message_type: 'text', body: '점심?' })).toBe('점심?')
  expect(replyText({ message_type: 'image', body: '' })).toBe('사진')
  expect(replyText({ message_type: 'video', body: '설명' })).toBe('동영상 · 설명')
  expect(replyText({ message_type: 'post_share', body: null })).toBe('게시물')
})

it('전송 취소했거나 볼 수 없는 원본은 내용을 보여 주지 않는다', () => {
  expect(replyText({ message_type: 'deleted', body: '비밀' })).toBe('전송을 취소한 메시지예요.')
  expect(replyText({ message_type: 'hidden', body: '비밀' })).toBe('볼 수 없는 메시지예요.')
})

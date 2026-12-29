import { expect, it } from 'vitest'
import { REACTIONS, stickers, stickerLabel, isNotice, messageActions, needsStamp, replyText, sameTurn, sentAt, stamp } from '../../src/views/chat/message'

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

it('공감은 서버가 받는 일곱 가지를 정해진 순서로 보여 준다', () => {
  expect(Object.keys(REACTIONS)).toEqual(['heart', 'laugh', 'wow', 'sad', 'angry', 'like', 'question'])
  expect(REACTIONS.question).toEqual({ symbol: '❓', label: '물음표' })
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

const at = (...parts) => new Date(...parts).toISOString()

it('첫 메시지, 날짜가 바뀐 때, 한 시간 넘게 벌어진 때에만 시각을 보여 준다', () => {
  expect(needsStamp(undefined, at(2026, 11, 29, 10, 0))).toBe(true)
  expect(needsStamp(at(2026, 11, 28, 23, 59), at(2026, 11, 29, 0, 1))).toBe(true)
  expect(needsStamp(at(2026, 11, 29, 10, 0), at(2026, 11, 29, 11, 0))).toBe(true)
  expect(needsStamp(at(2026, 11, 29, 10, 0), at(2026, 11, 29, 10, 59))).toBe(false)
})

it('시각은 오늘, 최근 7일, 그 전, 지난해에 따라 필요한 만큼만 보여 준다', () => {
  const now = new Date(2026, 11, 29, 23, 0)
  expect(stamp(at(2026, 11, 29, 0, 5), now)).toBe('오전 12:05')
  expect(stamp(at(2026, 11, 28, 22, 16), now)).toBe('(월) 오후 10:16')
  expect(stamp(at(2026, 11, 23, 9, 0), now)).toBe('(수) 오전 9:00')
  // 일주일 전은 오늘과 요일이 같아 날짜로 적는다.
  expect(stamp(at(2026, 11, 22, 9, 0), now)).toBe('12월 22일 오전 9:00')
  expect(stamp(at(2025, 11, 31, 9, 0), now)).toBe('2025년 12월 31일 오전 9:00')
})

it('초대·참여·나가기는 안내로 보여 준다', () => {
  expect(['invited', 'joined', 'left'].every(type => isNotice({ message_type: type }))).toBe(true)
  expect(['text', 'image', 'deleted'].some(type => isNotice({ message_type: type }))).toBe(false)
})

it('같은 사람이 이어 보낸 메시지만 한 묶음으로 본다', () => {
  const at = minute => new Date(2026, 11, 29, 9, minute).toISOString()
  const say = (handle, minute, type = 'text') => ({ message_type: type, sender: handle && { handle }, created_at: at(minute) })
  expect(sameTurn(say('minji', 0), say('minji', 5))).toBe(true)
  expect(sameTurn(say('minji', 0), say('doyun', 1))).toBe(false)
  // 사이에 시각이나 안내가 끼면 새 묶음이고, 누구인지 모르는 회원끼리는 묶지 않는다.
  expect(sameTurn(say('minji', 0), { ...say('minji', 0), created_at: new Date(2026, 11, 29, 11).toISOString() })).toBe(false)
  expect(sameTurn(say('minji', 0, 'invited'), say('minji', 1))).toBe(false)
  expect(sameTurn(say(null, 0), say(null, 1))).toBe(false)
  expect(sameTurn(undefined, say('minji', 1))).toBe(false)
})

it('물음표 스티커를 선택할 수 있고 단독 텍스트만 스티커로 표시한다', () => {
  expect(stickers).toContainEqual({ symbol: '❓', label: '물음표' })
  expect(stickerLabel({ message_type: 'text', body: '❓' })).toBe('물음표')
  expect(stickerLabel({ message_type: 'text', body: '정말❓' })).toBeUndefined()
  expect(stickerLabel({ message_type: 'deleted', body: '❓' })).toBeUndefined()
})

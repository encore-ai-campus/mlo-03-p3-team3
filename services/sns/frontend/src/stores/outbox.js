// 저장됐다는 답을 아직 받지 못한 채팅 메시지. 방을 옮겨도 남도록 화면 밖에 둔다.
// 새로고침하면 사라지므로 남아 있는 동안에는 창을 닫기 전에 브라우저가 한 번 묻는다.
import { reactive, watch } from 'vue'
import { session } from './session'

// { roomId, payload, state: 'waiting' | 'failed', reason, onWire, tried, passed }
//   onWire  지금 연결로 보냈고 답을 기다리는 중
//   tried   WebSocket으로 보낸 적이 있어 저장됐는지 모름
//   passed  뒤에 보낸 메시지가 먼저 저장됨
const outbox = reactive([])

export const unsent = roomId => outbox.filter(entry => entry.roomId === roomId)
export const waiting = roomId => unsent(roomId).filter(entry => entry.state === 'waiting')

export function enqueue(roomId, payload) {
  outbox.push({ roomId, payload, state: 'waiting', reason: '', onWire: false, tried: false, passed: false })
}

export function discard(entry) {
  const index = outbox.indexOf(entry)
  if (index !== -1) outbox.splice(index, 1)
}

// 회원이 '다시 보내기'를 누른 메시지. 요청 번호가 같아 이미 저장됐더라도 두 번 저장되지 않는다.
export function retry(entry) {
  discard(entry)
  enqueue(entry.roomId, entry.payload)
}

export function dropRoom(roomId) {
  const entries = unsent(roomId)
  entries.forEach(discard)
  return entries.length
}

// 저장된 메시지를 보관함에서 뺀다. answer는 내가 보낸 것에 대한 직접 답일 때만 참이다.
export function saved(roomId, message, answer = false) {
  if (message.sender?.handle !== session.user?.handle) return
  const entries = unsent(roomId)
  let index = entries.findIndex(entry => entry.payload.client_request_id === message.client_request_id)
  // 요청 번호를 돌려주지 않는 이전 서버와 함께 떠 있는 배포 중에는 보낸 순서와 내용으로 찾는다.
  if (index === -1 && answer && message.client_request_id === undefined) {
    index = entries.findIndex(entry => entry.state === 'waiting' && entry.payload.body === message.body)
  }
  if (index === -1) return
  entries.slice(0, index).forEach(entry => { entry.passed = true })
  discard(entries[index])
}

function fail(entry, reason) {
  Object.assign(entry, { state: 'failed', reason, onWire: false })
}

export function refused(roomId, requestId, reason) {
  const entry = waiting(roomId).find(item => item.payload.client_request_id === requestId)
  if (entry) fail(entry, reason)
  return !!entry
}

export function failRoom(roomId, reason) {
  waiting(roomId).forEach(entry => fail(entry, reason))
}

// 저장된 대화를 모두 확인한 뒤에 부른다. 한 연결의 메시지는 보낸 순서대로 처리되므로
// 뒤의 것만 저장됐다면 서버가 거절했고 그 답을 놓친 것이다. 지금 다시 보내면 순서가 바뀐다.
export function settle(roomId) {
  waiting(roomId).filter(entry => entry.passed).forEach(entry => fail(entry, '서버가 받지 않은 메시지예요.'))
}

// 다른 회원으로 바뀌면 앞사람의 메시지를 보내지 않는다.
watch(() => session.user?.handle, () => outbox.splice(0), { flush: 'sync' })

const confirmClose = event => event.preventDefault()
watch(() => outbox.length > 0, exists => {
  if (exists) globalThis.addEventListener?.('beforeunload', confirmClose)
  else globalThis.removeEventListener?.('beforeunload', confirmClose)
}, { flush: 'sync' })

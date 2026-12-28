import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { chat } from '../../src/api/user'
import { session } from '../../src/stores/session'
import { discard, enqueue, retry, saved, unsent, waiting } from '../../src/stores/outbox'
import { ANSWER_TIMEOUT, openConnection } from '../../src/views/chat/connection'

const ROOM = 7
const me = { handle: 'me' }

// 서버 흉내: 받은 순서대로 처리하고, 같은 요청 번호는 한 번만 저장한다(backend chat/service.py와 같은 규칙).
let server
let screen
let connection
let next

class FakeSocket {
  static OPEN = 1
  readyState = 0
  constructor() {
    server.sockets.push(this)
    queueMicrotask(() => {
      if (server.down) return this.drop(1006)
      if (server.closeCode) return this.drop(server.closeCode)
      this.readyState = 1
      this.answer({ type: 'ready' })
    })
  }
  answer(data) {
    if (this.readyState === 1) this.onmessage?.({ data: JSON.stringify(data) })
  }
  send(text) {
    const data = JSON.parse(text)
    server.frames.push(data)
    if (server.lose) return
    const answer = server.save(data)
    if (!server.mute) queueMicrotask(() => this.answer(answer))
  }
  drop(code = 1006) {
    this.readyState = 3
    this.onclose?.({ code })
  }
  close() {
    this.closed = true
    this.drop()
  }
}

function createServer() {
  return {
    sockets: [], frames: [], stored: [], refuse: new Set(), others: 0,
    down: false,      // 연결할 수 없음
    lose: false,      // 받기 전에 끊김
    mute: false,      // 저장했지만 답이 가지 않음
    old: false,       // 요청 번호를 돌려주지 않는 이전 서버
    save({ client_request_id: id, body }) {
      if (this.refuse.has(id) || this.refuse.has(body)) {
        return { type: 'error', code: 'RATE_LIMITED', detail: '요청이 너무 많습니다.', client_request_id: id }
      }
      let message = this.stored.find(item => item.client_request_id === id)
      if (!message) {
        message = { id: this.stored.length + 100, seq: this.stored.length + 1, room_id: ROOM, sender: me, client_request_id: id, body }
        this.stored.push(message)
      }
      return { type: 'message', ...this.view(message) }
    },
    view(message) {
      const copy = { ...message }
      if (this.old) delete copy.client_request_id
      return copy
    },
    get socket() { return this.sockets.at(-1) },
    get bodies() { return this.stored.map(item => item.body) },
  }
}

function open() {
  connection = openConnection(ROOM, {
    receive: data => { if (data.type === 'message') screen.set(data.seq, data.body) },
    sync: async () => {
      const page = await chat.messages(ROOM).catch(() => null)
      if (!page) return
      for (const message of page.items) {
        saved(ROOM, message)
        screen.set(message.seq, message.body)
      }
      connection.synced()
    },
  })
  return connection
}

function say(...bodies) {
  for (const body of bodies) {
    enqueue(ROOM, { client_request_id: `id-${++next}`, message_type: 'text', body })
    connection.flush()
  }
}

const settleDown = () => vi.advanceTimersByTimeAsync(0)
const reconnect = () => vi.advanceTimersByTimeAsync(30000)
const states = () => unsent(ROOM).map(entry => [entry.payload.body, entry.state])

function expectAllSaved(...bodies) {
  expect(server.bodies).toEqual(bodies)
  expect([...screen.values()]).toEqual(bodies)
  expect(unsent(ROOM)).toEqual([])
}

beforeEach(async () => {
  vi.useFakeTimers()
  vi.stubGlobal('WebSocket', FakeSocket)
  vi.stubGlobal('location', { protocol: 'http:', host: 'test' })
  server = createServer()
  screen = new Map()
  next = 0
  session.user = { ...me }
  vi.spyOn(chat, 'messages').mockImplementation(async () => {
    if (server.down) throw new Error('끊김')
    return { items: server.stored.map(item => server.view(item)), has_more: false }
  })
  vi.spyOn(chat, 'send').mockImplementation(async (id, payload) => {
    if (server.down) throw new Error('끊김')
    const { type, ...answer } = server.save(payload)
    if (type === 'error') throw Object.assign(new Error(answer.detail), { status: 429 })
    return answer
  })
  open()
  await settleDown()
})

afterEach(() => {
  connection.stop()
  session.user = null
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

it('저장됐다는 답을 받으면 보관함에서 빼고 다시 보내지 않는다', async () => {
  say('하나', '둘')
  expect(states()).toEqual([['하나', 'waiting'], ['둘', 'waiting']])
  await settleDown()
  expectAllSaved('하나', '둘')
  server.socket.drop()
  await reconnect()
  expect(server.frames).toHaveLength(2)
})

it('전송 직후 끊겨 저장되지 않은 메시지를 다시 붙어 보낸 순서대로 보낸다', async () => {
  server.lose = true
  say('하나', '둘', '셋')
  server.socket.drop()
  expect(waiting(ROOM).map(entry => entry.onWire)).toEqual([false, false, false])
  server.lose = false
  await reconnect()
  expectAllSaved('하나', '둘', '셋')
  expect(server.frames.slice(3).map(frame => frame.client_request_id)).toEqual(['id-1', 'id-2', 'id-3'])
})

it('저장된 뒤 답만 못 받은 메시지는 다시 보내지 않고 없는 것만 보낸다', async () => {
  server.mute = true
  say('하나', '둘')
  server.lose = true
  say('셋')
  server.socket.drop()
  server.lose = server.mute = false
  await reconnect()
  expectAllSaved('하나', '둘', '셋')
  expect(server.frames.slice(3).map(frame => frame.body)).toEqual(['셋'])
})

it('저장된 대화를 확인하기 전에는 다시 보내지 않는다', async () => {
  server.lose = true
  say('하나')
  server.socket.drop()
  server.lose = false
  chat.messages.mockRejectedValueOnce(new Error('끊김'))
  await reconnect()
  expect(server.frames).toHaveLength(1)
  connection.synced()
  await settleDown()
  expectAllSaved('하나')
})

it('끊긴 동안 새로 쓴 메시지는 저장됐는지 모르는 앞의 메시지보다 먼저 가지 않는다', async () => {
  server.lose = true
  say('하나')
  server.socket.drop()
  server.lose = false
  say('둘')
  await settleDown()
  expect(chat.send).not.toHaveBeenCalled()
  await reconnect()
  expectAllSaved('하나', '둘')
})

it('서버가 거절한 메시지는 내용과 이유를 남기고 자동으로 다시 보내지 않는다', async () => {
  server.refuse.add('둘')
  say('하나', '둘', '셋')
  await settleDown()
  expect(server.bodies).toEqual(['하나', '셋'])
  expect(states()).toEqual([['둘', 'failed']])
  expect(unsent(ROOM)[0].reason).toBe('요청이 너무 많습니다.')

  server.refuse.clear()
  server.socket.drop()
  await reconnect()
  expect(server.bodies).toEqual(['하나', '셋'])

  retry(unsent(ROOM)[0])
  connection.flush()
  await settleDown()
  expectAllSaved('하나', '셋', '둘')
})

it('거절했다는 답을 놓쳐도 뒤의 메시지가 저장됐으면 다시 보내 순서를 바꾸지 않는다', async () => {
  server.refuse.add('하나')
  server.mute = true
  say('하나', '둘')
  server.lose = true
  say('셋')
  server.socket.drop()
  server.lose = server.mute = false
  server.refuse.clear()
  await reconnect()
  expect(server.bodies).toEqual(['둘', '셋'])
  expect(states()).toEqual([['하나', 'failed']])
  discard(unsent(ROOM)[0])
  expectAllSaved('둘', '셋')
})

it('여러 번 끊겨도 유실·중복·순서 바뀜이 없다', async () => {
  const bodies = []
  for (let turn = 0; turn < 60; turn++) {
    server.lose = turn % 3 === 1
    server.mute = turn % 3 === 2
    const words = [`${turn}-가`, `${turn}-나`]
    bodies.push(...words)
    say(...words)
    if (turn % 2) server.socket.drop()
    // 저장됐는지 모르는 채로 연결을 옮기는 경우도 섞는다.
    if (turn % 5 === 0) await reconnect()
    if (server.lose || server.mute) server.socket.drop()
    server.lose = server.mute = false
    await reconnect()
  }
  expectAllSaved(...bodies)
  expect(server.frames.length).toBeGreaterThan(bodies.length)
})

it('연결은 살아 있는 듯한데 답이 없으면 다시 붙어 확인한다', async () => {
  server.lose = true
  say('하나')
  const first = server.socket
  await vi.advanceTimersByTimeAsync(ANSWER_TIMEOUT - 1)
  expect(server.sockets).toHaveLength(1)
  server.lose = false
  await vi.advanceTimersByTimeAsync(1)
  expect(first.closed).toBe(true)
  expectAllSaved('하나')
})

it('WebSocket에 붙지 못하면 REST로 하나씩 순서대로 보내고, 거절되면 남긴다', async () => {
  server.closeCode = 4503
  server.socket.drop()
  server.refuse.add('둘')
  say('하나', '둘', '셋')
  await settleDown()
  expect(server.frames).toEqual([])
  expect(server.bodies).toEqual(['하나', '셋'])
  expect(states()).toEqual([['둘', 'failed']])
})

it('REST로도 닿지 못하면 기다렸다가 다시 붙어 보낸다', async () => {
  server.down = true
  server.socket.drop()
  say('하나', '둘')
  await reconnect()
  expect(states()).toEqual([['하나', 'waiting'], ['둘', 'waiting']])
  server.down = false
  await reconnect()
  expectAllSaved('하나', '둘')
})

it('로그인이 풀리거나 방에서 나가게 되면 실패로 알리고 내용을 남긴다', async () => {
  server.lose = true
  say('하나')
  server.socket.drop(4401)
  await reconnect()
  expect(states()).toEqual([['하나', 'failed']])
  expect(server.sockets).toHaveLength(1)
})

it('방을 옮겨도 남은 메시지를 마저 보낸 뒤 연결을 끊는다', async () => {
  server.lose = true
  say('하나', '둘')
  connection.leave()
  const seen = screen.size
  server.socket.drop()
  server.lose = false
  await reconnect()
  expect(server.bodies).toEqual(['하나', '둘'])
  expect(unsent(ROOM)).toEqual([])
  expect(screen.size).toBe(seen)
  const { length } = server.sockets
  expect(server.socket.closed).toBe(true)
  await reconnect()
  expect(server.sockets).toHaveLength(length)
})

it('남은 메시지가 없으면 방을 옮길 때 바로 끊는다', () => {
  connection.leave()
  expect(server.socket.closed).toBe(true)
})

it('나간 방에 돌아오면 새 연결 하나가 이어서 보낸다', async () => {
  server.lose = true
  say('하나')
  connection.leave()
  const left = server.socket
  server.lose = false
  open()
  expect(left.closed).toBe(true)
  await settleDown()
  expectAllSaved('하나')
})

it('다른 회원으로 로그인하면 앞사람의 메시지를 보내지 않는다', async () => {
  server.lose = true
  say('하나')
  connection.leave()
  server.socket.drop()
  server.lose = false
  session.user = { handle: 'other' }
  await reconnect()
  expect(server.bodies).toEqual([])
  expect(server.sockets).toHaveLength(1)
})

it('남이 보낸 메시지를 내 메시지의 답으로 보지 않는다', () => {
  server.lose = true
  say('안녕')
  saved(ROOM, { client_request_id: undefined, sender: { handle: 'other' }, body: '안녕' }, true)
  expect(states()).toEqual([['안녕', 'waiting']])
})

it('요청 번호를 돌려주지 않는 이전 서버와도 유실과 중복이 없다', async () => {
  server.old = true
  say('ㅋㅋ', 'ㅋㅋ')
  await settleDown()
  expectAllSaved('ㅋㅋ', 'ㅋㅋ')
  server.mute = true
  say('하나')
  server.lose = true
  say('둘')
  server.socket.drop()
  server.lose = server.mute = false
  await reconnect()
  expectAllSaved('ㅋㅋ', 'ㅋㅋ', '하나', '둘')
})

it('답을 기다리거나 실패한 메시지가 있는 동안에만 창을 닫기 전에 묻는다', async () => {
  const add = vi.fn()
  const remove = vi.fn()
  vi.stubGlobal('addEventListener', add)
  vi.stubGlobal('removeEventListener', remove)
  say('하나')
  expect(add).toHaveBeenCalledWith('beforeunload', expect.any(Function))
  await settleDown()
  expect(remove).toHaveBeenCalledWith('beforeunload', add.mock.calls[0][1])
})

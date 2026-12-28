// 대화방 하나의 WebSocket 연결과 보내기. 답을 받을 때까지 메시지를 보관함(stores/outbox)에 두고,
// 끊기면 다시 붙어 저장된 대화를 확인한 뒤 없는 것만 같은 요청 번호로 보낸 순서대로 다시 보낸다.
import { chat } from '../../api/user'
import { failRoom, refused, saved, settle, waiting } from '../../stores/outbox'

// 보낸 뒤 이만큼 아무 답이 없으면 끊긴 것으로 보고 다시 붙는다.
export const ANSWER_TIMEOUT = 20000

// 방을 나간 뒤에도 남은 메시지를 보내고 있는 연결
const leaving = new Map()

// receive: 서버 이벤트를 화면에 반영한다.
// sync: 저장된 대화를 끝까지 다시 읽고, 마치면 돌려받은 연결의 synced()를 부른다.
export function openConnection(id, { receive, sync }) {
  let socket = null
  let reopenTimer = null
  let answerTimer = null
  let delay = 1000
  let ready = false
  let live = false
  let posting = false
  let stopped = false

  leaving.get(id)?.stop()

  function drop() {
    clearTimeout(reopenTimer)
    clearTimeout(answerTimer)
    answerTimer = null
    ready = live = false
    waiting(id).forEach(entry => { entry.onWire = false })
    if (!socket) return
    socket.onclose = null
    socket.onmessage = null
    socket.close()
    socket = null
  }

  function stop() {
    stopped = true
    drop()
    if (leaving.get(id) === connection) leaving.delete(id)
  }

  function open() {
    drop()
    socket = new WebSocket(chat.socketUrl(id))
    socket.onmessage = event => {
      clearTimeout(answerTimer)
      answerTimer = null
      const data = JSON.parse(event.data)
      if (data.type === 'ready') {
        delay = 1000
        ready = true
        sync()
      } else if (data.type === 'error' && refused(id, data.client_request_id, data.detail)) {
        // 실패는 그 메시지 옆에 표시한다.
      } else {
        if (data.type === 'message' && data.room_id === id) saved(id, data, true)
        receive(data)
      }
      watchAnswer()
      finishLeaving()
    }
    socket.onclose = event => {
      socket = null
      drop()
      if (event.code === 4401 || event.code === 4403) {
        failRoom(id, event.code === 4401 ? '로그인이 풀려 보내지 못했어요.' : '이 대화방에 보낼 수 없어요.')
        finishLeaving()
        return
      }
      // 서버가 내려가 있을 때 계속 두드리지 않도록 간격을 30초까지 늘린다.
      delay = Math.min(delay * 2, 30000)
      reopenTimer = setTimeout(() => { if (!finishLeaving()) open() }, delay)
      post()
    }
  }

  function watchAnswer() {
    if (answerTimer || !waiting(id).some(entry => entry.onWire)) return
    answerTimer = setTimeout(() => { if (!finishLeaving()) open() }, ANSWER_TIMEOUT)
  }

  function flush() {
    if (!live) return post()
    for (const entry of waiting(id).filter(item => !item.onWire)) {
      socket.send(JSON.stringify({ type: 'send', ...entry.payload }))
      entry.onWire = entry.tried = true
    }
    watchAnswer()
  }

  // WebSocket에 붙지 못하는 동안에는 REST로 하나씩 보낸다. 저장됐는지 모르는 메시지가 있으면
  // 순서가 바뀌지 않도록 다시 붙을 때까지 기다린다.
  async function post() {
    if (posting) return
    posting = true
    while (!stopped && !socket && !waiting(id).some(entry => entry.tried)) {
      const [entry] = waiting(id)
      if (!entry) break
      try {
        const message = await chat.send(id, entry.payload)
        saved(id, message, true)
        if (!stopped) receive({ type: 'message', ...message })
      } catch (err) {
        // 그 사이 WebSocket으로 다시 보냈으면 그쪽 답을 따른다.
        if (entry.tried) break
        // 서버에 닿지 못했거나 서버가 잠시 멈췄으면 순서를 지켜 다음 연결 때 다시 보낸다.
        if (!(err.status >= 400 && err.status < 500)) break
        refused(id, entry.payload.client_request_id, err.message)
      }
    }
    posting = false
    finishLeaving()
  }

  function read(seq) {
    if (socket?.readyState !== WebSocket.OPEN) return false
    socket.send(JSON.stringify({ type: 'read', seq }))
    return true
  }

  // 화면이 저장된 대화를 끝까지 확인했다. 여기부터는 보내는 대로 바로 나간다.
  function synced() {
    if (!ready) return
    settle(id)
    live = true
    flush()
  }

  function finishLeaving() {
    if (leaving.get(id) !== connection || waiting(id).length) return false
    stop()
    return true
  }

  // 방을 옮기거나 화면을 닫는다. 답을 기다리는 메시지가 있으면 화면 없이 마저 보낸 뒤 끊는다.
  function leave() {
    if (stopped) return
    receive = () => {}
    sync = async () => {
      const current = socket
      try {
        const page = await chat.messages(id, { limit: 50 })
        if (socket !== current || stopped) return
        page.items.forEach(message => saved(id, message))
        synced()
        finishLeaving()
      } catch {
        // 연결을 닫으면 간격을 두고 다시 붙어 처음부터 확인한다.
        if (socket === current) current?.close()
      }
    }
    leaving.set(id, connection)
    if (!finishLeaving() && ready && !live) sync()
  }

  const connection = { flush, read, synced, leave, stop }
  open()
  return connection
}

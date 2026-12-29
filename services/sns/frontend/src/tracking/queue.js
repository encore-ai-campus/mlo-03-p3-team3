import { BATCH, MAX_WAITING, RETRY_MS, SEND_MS } from './config'

const device = () => /Mobi|Android/i.test(navigator.userAgent) ? 'mobile' : 'desktop'

// keepalive라서 화면을 닫아도 보내던 요청이 끝까지 간다.
async function post(body) {
  const response = await fetch('/api/events', {
    method: 'POST', credentials: 'same-origin', keepalive: true,
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  })
  return response.status
}

// 이벤트를 모아 30초마다, 또는 20건이 되면 보낸다. 실패는 여기서 끝내고 화면에 알리지 않는다.
export function createQueue({ visitId, uuid = () => crypto.randomUUID() }) {
  let waiting = []
  const flying = new Set()
  let timer = null
  let retries = 0

  function schedule(delay) {
    clearTimeout(timer)
    timer = setTimeout(tick, delay)
  }
  // 이용 단위가 바뀌었으면 앞 단위의 이벤트부터 따로 보낸다.
  function take(events) {
    const size = events.findIndex((event, i) => i === BATCH || event.visit !== events[0].visit)
    return size < 0 ? events : events.slice(0, size)
  }
  // 다시 보낼 필요가 없으면 true. 4xx는 다시 보내도 같으므로 버린다.
  async function deliver(batch) {
    batch.forEach(item => flying.add(item))
    const status = await post({
      session_id: batch[0].visit,
      sent_at: new Date().toISOString(),
      device: device(),
      events: batch.map(item => item.event),
    }).catch(() => 0)
    batch.forEach(item => flying.delete(item))
    const done = status > 0 && status < 500
    if (done) waiting = waiting.filter(item => !batch.includes(item))
    return done
  }
  async function tick() {
    timer = null
    if (flying.size) return schedule(SEND_MS)
    if (!waiting.length) return
    const batch = take(waiting)
    if (!await deliver(batch)) {
      if (retries < RETRY_MS.length) return schedule(RETRY_MS[retries++])
      waiting = waiting.filter(item => !batch.includes(item))
    }
    retries = 0
    if (waiting.length) schedule(waiting.length >= BATCH ? 0 : SEND_MS)
  }
  return {
    push(event_type, payload) {
      waiting.push({
        visit: visitId(),
        event: { event_id: uuid(), event_type, occurred_at: new Date().toISOString(), payload },
      })
      if (waiting.length > MAX_WAITING) waiting.shift()
      if (waiting.length >= BATCH && !retries && !flying.size) schedule(0)
      else if (timer === null) schedule(SEND_MS)
    },
    // 탭을 떠날 때 남은 것을 한꺼번에 보낸다. 실패한 것은 남겨 두고 돌아오면 다시 보낸다.
    flush() {
      let rest = waiting.filter(item => !flying.has(item))
      const sent = []
      while (rest.length) {
        const batch = take(rest)
        rest = rest.slice(batch.length)
        sent.push(deliver(batch))
      }
      return Promise.all(sent)
    },
    clear() {
      clearTimeout(timer)
      timer = null
      retries = 0
      waiting = []
    },
  }
}

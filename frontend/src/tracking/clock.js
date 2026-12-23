import { IDLE_MS } from './config'

// 사용자가 화면을 보고 있다고 볼 수 있는 동안만 흐르는 시계.
// 탭·포커스·가림은 hold()로 멈추고, 입력이 끊기면 마지막 입력 뒤 60초에서 스스로 멈춘다.
export function createClock(now = () => performance.now()) {
  const holds = new Set()
  const listeners = []
  let total = 0
  let since = now()
  let input = since

  function time() {
    return since === null ? total : total + Math.max(0, Math.min(now(), input + IDLE_MS) - since)
  }
  function stop() {
    total = time()
    since = null
    listeners.forEach(listener => listener())
  }
  function start() {
    since = input = now()
  }
  return {
    time,
    // 멈출 때마다 부른다. 끊기지 않고 본 시간을 여기서 끊는다.
    onBreak: listener => listeners.push(listener),
    hold(reason, on) {
      if (on) holds.add(reason)
      else holds.delete(reason)
      if (holds.size && since !== null) stop()
      else if (!holds.size && since === null) start()
    },
    touch() {
      if (since !== null && now() - input > IDLE_MS) {
        stop()
        start()
      } else input = now()
    },
  }
}

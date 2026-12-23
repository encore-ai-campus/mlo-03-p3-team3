import { createClock } from './clock'
import { ENABLED, LOGOUT_WAIT_MS } from './config'
import { createExposure } from './exposure'
import { createQueue } from './queue'
import { createVisit } from './visit'

const INPUTS = ['pointerdown', 'pointermove', 'keydown', 'wheel', 'touchmove', 'scroll']
const PLAYBACK = ['play', 'pause', 'timeupdate', 'seeking', 'ended']

let tracker

// 게시물을 처음 보여 줄 때 시작한다. 지원하지 않는 브라우저에서는 null이고 아무것도 재지 않는다.
export function tracking() {
  if (tracker === undefined) {
    const supported = ENABLED && typeof IntersectionObserver !== 'undefined' && !!globalThis.crypto?.randomUUID
    tracker = supported ? start() : null
  }
  return tracker
}

function start() {
  const clock = createClock()
  const visit = createVisit()
  const queue = createQueue({ visitId: visit.id })
  const exposure = createExposure({ clock, send: queue.push, countView: visit.countView })

  const focus = () => clock.hold('focus', !document.hasFocus())
  const visibility = () => {
    clock.hold('hidden', document.hidden)
    if (document.hidden) {
      exposure.pause()
      queue.flush()
    } else exposure.resume()
  }
  window.addEventListener('focus', focus)
  window.addEventListener('blur', focus)
  document.addEventListener('visibilitychange', visibility)
  INPUTS.forEach(type => document.addEventListener(type, clock.touch, { capture: true, passive: true }))
  PLAYBACK.forEach(type => document.addEventListener(type, exposure.media, true))
  focus()
  visibility()
  return { clock, visit, queue, exposure }
}

// 서버는 로그인 정보로 회원을 정하므로, 로그아웃하기 전에 남은 것을 보내고 비운다.
export async function endVisit() {
  if (!tracker) return
  const { exposure, queue, visit } = tracker
  exposure.clear()
  await Promise.race([queue.flush(), new Promise(resolve => { setTimeout(resolve, LOGOUT_WAIT_MS) })])
  queue.clear()
  visit.reset()
}

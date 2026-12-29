import { MAX_MS } from './config'

// 시계와 재생 위치는 조금씩 어긋난다. 이보다 크게 앞서면 시계가 멈춘 동안 재생된 것이다.
const JITTER_MS = 50
// 재생 막대를 끄는 동안 여러 번 오는 이동을 한 번으로 센다.
const SEEK_GAP_MS = 500

// 동영상 하나를 노출 한 번 동안 잰다. video.played는 탭을 숨긴 동안의 재생도 담아서 직접 더한다.
// plays는 이미 재생 중이던 동영상을 이어서 잴 때 1이다.
export function createMeter(video, clock, plays, now = () => performance.now()) {
  const ranges = []
  let pauses = 0
  let seeks = 0
  let replays = 0
  let watched = 0
  let ended = false
  let seekedAt = -Infinity
  let place = 0
  let time = 0

  // 세지 않고 지금 위치부터 다시 잰다.
  function mark() {
    place = video.currentTime
    time = clock.time()
  }
  // 앞서 잰 위치부터 지금까지를 본 것으로 더한다. 버퍼링으로 멈춘 시간은 위치가 그대로라 들어가지 않는다.
  function step() {
    const rate = video.playbackRate || 1
    const played = (video.currentTime - place) / rate * 1000
    const passed = clock.time() - time
    if (!video.seeking && played > 0 && passed > 0) {
      const seen = played <= passed + JITTER_MS ? played : passed
      const end = video.currentTime
      const start = end - seen / 1000 * rate
      const last = ranges.at(-1)
      if (last && Math.abs(last[1] - start) < 0.01) last[1] = end
      else ranges.push([start, end])
      watched += seen
    }
    mark()
  }
  function covered() {
    let total = 0
    let reach = 0
    for (const [start, end] of [...ranges].sort((a, b) => a[0] - b[0])) {
      total += Math.max(0, end - Math.max(start, reach))
      reach = Math.max(reach, end)
    }
    return { total, reach }
  }
  mark()
  return {
    video, mark, step,
    // counting이 false면 화면 밖에서 재생 중이라 횟수만 센다.
    handle(type, counting) {
      if (type === 'seeking') {
        // 끝난 뒤 다시 재생하면 브라우저가 처음으로 옮긴다. 이것은 건너뛰기가 아니다.
        const rewind = ended && video.currentTime < 0.5
        if (!rewind) {
          if (now() - seekedAt > SEEK_GAP_MS) seeks += 1
          seekedAt = now()
          ended = false
        }
        return mark()
      }
      if (counting) step()
      else mark()
      if (type === 'play') {
        plays += 1
        if (ended) replays += 1
        ended = false
      } else if (type === 'pause' && !video.ended) pauses += 1
      else if (type === 'ended') ended = true
    },
    // 본 것이 없거나 길이를 알 수 없으면 null
    report() {
      const duration = video.duration * 1000
      const watched_ms = Math.min(MAX_MS, Math.round(watched))
      if (!plays || !watched_ms || !Number.isFinite(duration)) return null
      const { total, reach } = covered()
      const seen = Math.min(duration, total * 1000)
      return {
        duration_ms: Math.round(duration),
        watched_ms,
        covered_ms: Math.round(seen),
        max_progress_pct: Math.min(100, Math.floor(reach * 100_000 / duration)),
        play_count: plays, pause_count: pauses, seek_count: seeks, replay_count: replays,
        autoplay: video.autoplay,
        completed: seen >= duration * 0.95,
      }
    },
  }
}

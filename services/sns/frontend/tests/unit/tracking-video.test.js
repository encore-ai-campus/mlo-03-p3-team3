import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createClock } from '../../src/tracking/clock'
import { createExposure } from '../../src/tracking/exposure'

// 번호는 docs/design/behavior-events.md §8의 시험할 상황이다.
let clock, exposure, sent, look, article, video

// 브라우저의 <video>처럼 시간이 흐르면 재생되고 0.25초마다 timeupdate를 보낸다.
class FakeVideo {
  constructor(duration = 30) {
    Object.assign(this, { duration, currentTime: 0, paused: true, ended: false, seeking: false, playbackRate: 1, autoplay: false, isConnected: true, stalled: false })
  }
  closest() { return article }
  fire(type) { exposure.media({ type, target: this }) }
  play() {
    if (this.ended) this.seek(0)
    this.paused = this.ended = false
    this.fire('play')
  }
  pause() {
    this.paused = true
    this.fire('pause')
  }
  seek(to) {
    this.currentTime = to
    this.ended = false
    this.fire('seeking')
  }
  tick(ms) {
    if (this.paused || this.stalled) return
    this.currentTime = Math.min(this.duration, this.currentTime + ms / 1000 * this.playbackRate)
    this.fire('timeupdate')
    if (this.currentTime < this.duration) return
    this.paused = this.ended = true
    this.fire('pause')
    this.fire('ended')
  }
}
const run = ms => {
  for (let left = ms; left > 0; left -= 250) {
    vi.advanceTimersByTime(Math.min(250, left))
    video.tick(Math.min(250, left))
  }
}
const show = ratio => look([{
  target: article, isIntersecting: ratio > 0, intersectionRatio: ratio,
  intersectionRect: { width: 470, height: 600 * ratio }, rootBounds: { height: 800 },
}])
const watched = () => sent.filter(event => event.type === 'video.watched')

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('IntersectionObserver', class {
    constructor(callback) { look = callback }
    observe() {}
    unobserve() {}
  })
  sent = []
  article = {}
  video = new FakeVideo()
  clock = createClock()
  exposure = createExposure({ clock, send: (type, payload) => sent.push({ type, ...payload }), countView: () => 1 })
  exposure.add(article, () => ({ post_id: 7, content_type: 'video', surface: 'home_latest', position: 1 }))
  show(1)
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

it('7. 정지한 시간은 넣지 않고 노출과 같은 번호로 보낸다', () => {
  video.play()
  run(6000)
  video.pause()
  run(10_000)
  video.play()
  run(3000)
  exposure.finish(article, 'navigate')
  expect(sent.map(event => event.type)).toEqual(['post.exposed', 'video.watched'])
  expect(sent[1]).toEqual({
    type: 'video.watched', impression_id: sent[0].impression_id, post_id: 7, surface: 'home_latest',
    duration_ms: 30_000, watched_ms: 9000, covered_ms: 9000, max_progress_pct: 30,
    play_count: 2, pause_count: 1, seek_count: 0, replay_count: 0, autoplay: false, completed: false,
  })
})

it('8. 건너뛴 구간은 본 것이 아니고, 막대를 끄는 동안의 이동은 한 번으로 센다', () => {
  video.play()
  run(5000)
  for (const to of [8, 14, 20]) {
    video.seek(to)
    vi.advanceTimersByTime(100)
  }
  run(4000)
  exposure.finish(article, 'navigate')
  expect(watched()).toMatchObject([{ watched_ms: 9000, covered_ms: 9000, seek_count: 1, max_progress_pct: 80, completed: false }])
})

it('9. 두 번 보면 재생 시간만 두 배가 된다', () => {
  video.play()
  run(30_000)
  video.play()
  run(30_000)
  exposure.finish(article, 'navigate')
  expect(watched()).toMatchObject([{
    watched_ms: 60_000, covered_ms: 30_000, max_progress_pct: 100,
    play_count: 2, pause_count: 0, seek_count: 0, replay_count: 1, completed: true,
  }])
})

it('뒤로 돌려 겹쳐 본 구간은 한 번만 센다', () => {
  video.play()
  run(10_000)
  video.seek(4)
  run(8000)
  exposure.finish(article, 'navigate')
  expect(watched()).toMatchObject([{ watched_ms: 18_000, covered_ms: 12_000, seek_count: 1, replay_count: 0 }])
})

it('탭을 숨긴 동안 재생된 것은 빼고, 돌아오면 새 노출로 이어서 잰다', () => {
  video.play()
  run(3000)
  clock.hold('hidden', true)
  exposure.pause()
  run(10_000)
  clock.hold('hidden', false)
  exposure.resume()
  run(2000)
  exposure.finish(article, 'navigate')
  expect(watched()).toMatchObject([
    { watched_ms: 3000, covered_ms: 3000, play_count: 1 },
    { watched_ms: 2000, covered_ms: 2000, play_count: 1, max_progress_pct: 50 },
  ])
})

it('다른 창을 쓰거나 메뉴에 가린 동안의 재생도 뺀다', () => {
  video.play()
  run(3100)
  clock.hold('focus', true)
  run(5000)
  clock.hold('focus', false)
  run(2000)
  exposure.finish(article, 'navigate')
  expect(watched()).toMatchObject([{ watched_ms: 5100, covered_ms: 5100 }])
})

it('화면 밖으로 나간 뒤의 재생은 세지 않는다', () => {
  video.play()
  run(3000)
  show(0)
  run(5000)
  show(1)
  run(1000)
  exposure.finish(article, 'navigate')
  expect(watched()).toMatchObject([{ watched_ms: 3000 }, { watched_ms: 1000, play_count: 1 }])
})

it('손을 대지 않아도 재생 중이면 60초를 넘겨도 계속 재고, 버퍼링 시간은 뺀다', () => {
  video.duration = 200
  video.play()
  run(100_000)
  video.stalled = true
  run(5000)
  video.stalled = false
  run(20_000)
  exposure.finish(article, 'navigate')
  expect(sent[0].visible_ms).toBe(125_000)
  expect(watched()).toMatchObject([{ watched_ms: 120_000, covered_ms: 120_000 }])
})

it('2배속은 실제로 걸린 시간과 본 구간을 따로 센다', () => {
  video.playbackRate = 2
  video.play()
  run(5000)
  exposure.finish(article, 'navigate')
  expect(watched()).toMatchObject([{ watched_ms: 5000, covered_ms: 10_000 }])
})

it('재생하지 않았거나 길이를 알 수 없으면 보내지 않는다', () => {
  run(3000)
  video.seek(5)
  exposure.pause()
  exposure.resume()
  video.duration = NaN
  video.play()
  run(1000)
  exposure.finish(article, 'navigate')
  expect(sent.map(event => event.type)).toEqual(['post.exposed', 'post.exposed'])
})

it('한 게시물의 동영상 두 개는 따로 보낸다', () => {
  video.play()
  run(2000)
  video.isConnected = false
  video.paused = true
  video = new FakeVideo(10)
  video.play()
  run(4000)
  exposure.finish(article, 'navigate')
  expect(watched()).toMatchObject([{ duration_ms: 30_000, watched_ms: 2000 }, { duration_ms: 10_000, watched_ms: 4000 }])
})

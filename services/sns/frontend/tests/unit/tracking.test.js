import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { contentType } from '../../src/composables/exposure'
import { createClock } from '../../src/tracking/clock'
import { createExposure } from '../../src/tracking/exposure'
import { createQueue } from '../../src/tracking/queue'
import { createVisit } from '../../src/tracking/visit'

// 번호는 docs/design/behavior-events.md §8의 시험할 상황이다.
const SCREEN = 800
const wait = ms => vi.advanceTimersByTimeAsync(ms)

beforeEach(() => vi.useFakeTimers())
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

function memory() {
  const data = new Map()
  return {
    getItem: key => data.get(key) ?? null,
    setItem: (key, value) => data.set(key, value),
    removeItem: key => data.delete(key),
  }
}

describe('보인 시간', () => {
  let clock, exposure, sent, look, watched

  beforeEach(() => {
    watched = new Set()
    vi.stubGlobal('IntersectionObserver', class {
      constructor(callback) { look = callback }
      observe(element) { watched.add(element) }
      unobserve(element) { watched.delete(element) }
    })
    sent = []
    clock = createClock()
    const visit = createVisit(memory())
    exposure = createExposure({ clock, send: (type, payload) => sent.push({ type, ...payload }), countView: visit.countView })
  })
  const card = (post_id, height = 600) => {
    const element = { post_id, height }
    exposure.add(element, () => ({ post_id, content_type: 'text', surface: 'home_latest', position: post_id }))
    return element
  }
  // 화면에 보이는 높이를 알린다. [[글, 높이], …]
  const show = (...items) => look(items.map(([target, height]) => ({
    target, isIntersecting: height > 0, intersectionRatio: height / target.height,
    intersectionRect: { width: 470, height }, rootBounds: { height: SCREEN },
  })))

  it('1·2. 보인 시간을 재고 0.2초 만에 지나간 글도 남긴다', async () => {
    const [a, b] = [card(1), card(2)]
    show([a, 600])
    await wait(5000)
    show([a, 0], [b, 600])
    await wait(200)
    show([b, 0])
    await wait(500)
    expect(sent).toMatchObject([
      { type: 'post.exposed', post_id: 1, nth: 1, visible_ms: 5000, max_continuous_ms: 5000, primary_ms: 5000, max_ratio: 1, exit_reason: 'scroll' },
      { post_id: 2, position: 2, visible_ms: 200, exit_reason: 'scroll' },
    ])
  })

  it('추천 목록의 번호는 있을 때만 보낸다', async () => {
    const element = { post_id: 1, height: 600 }
    exposure.add(element, () => ({ post_id: 1, content_type: 'text', surface: 'home_recommended', position: 1, feed_request_id: 'r-1' }))
    const plain = card(2)
    show([element, 600])
    await wait(1000)
    show([element, 0], [plain, 600])
    await wait(1000)
    show([plain, 0])
    await wait(500)
    expect(sent[0]).toMatchObject({ post_id: 1, feed_request_id: 'r-1' })
    expect(sent[1].post_id).toBe(2)
    expect(sent[1]).not.toHaveProperty('feed_request_id')
  })

  it('시작 시각은 처음 보인 때이고, 자리를 비운 시간이 끼어도 그대로다', async () => {
    vi.setSystemTime('2026-12-29T00:00:00.000Z')
    const a = card(1)
    await wait(3000)
    show([a, 600])
    await wait(1000)
    clock.hold('cover', true)
    await wait(20_000)
    clock.hold('cover', false)
    await wait(1000)
    exposure.finish(a, 'navigate')
    expect(sent[0]).toMatchObject({ started_at: '2026-12-29T00:00:03.000Z', visible_ms: 2000 })
  })

  it('지금 보이는 글만 노출 번호를 돌려주고, 그 번호가 노출 기록의 번호와 같다', async () => {
    const a = card(1)
    expect(exposure.current(a)).toBeUndefined()
    show([a, 600])
    const first = exposure.current(a)
    await wait(1000)
    show([a, 0])
    await wait(500)
    expect(sent[0].impression_id).toBe(first)
    expect(exposure.current(a)).toBeUndefined()
    show([a, 600])
    expect(exposure.current(a)).not.toBe(first)
  })

  it('절반이 안 보이면 재지 않는다', async () => {
    const a = card(1)
    show([a, 290])
    await wait(3000)
    show([a, 0])
    await wait(1000)
    expect(sent).toEqual([])
  })

  it('3. 탭을 떠나면 그때까지 보내고 돌아오면 새로 잰다', async () => {
    const a = card(1)
    show([a, 540])
    await wait(2000)
    clock.hold('hidden', true)
    exposure.pause()
    expect(sent).toMatchObject([{ visible_ms: 2000, exit_reason: 'hidden' }])
    await wait(30_000)
    clock.hold('hidden', false)
    exposure.resume()
    await wait(1000)
    exposure.finish(a, 'navigate')
    expect(sent[1]).toMatchObject({ nth: 2, visible_ms: 1000, primary_ms: 1000, max_ratio: 0.9, exit_reason: 'navigate' })
    expect(sent[1].impression_id).not.toBe(sent[0].impression_id)
  })

  it('탭을 떠나 있는 사이 화면에서 벗어난 글은 돌아와도 재지 않는다', async () => {
    const [a, b] = [card(1), card(2)]
    show([a, 600])
    await wait(1000)
    clock.hold('hidden', true)
    exposure.pause()
    show([a, 580])
    show([a, 0], [b, 600])
    clock.hold('hidden', false)
    exposure.resume()
    await wait(1000)
    exposure.clear()
    expect(sent).toMatchObject([
      { post_id: 1, visible_ms: 1000, exit_reason: 'hidden' },
      { post_id: 2, visible_ms: 1000, exit_reason: 'navigate' },
    ])
  })

  it('다른 창을 쓰거나 메뉴에 가린 동안은 멈췄다가 이어서 잰다', async () => {
    const a = card(1)
    show([a, 600])
    await wait(3000)
    clock.hold('focus', true)
    clock.hold('menu', true)
    await wait(10_000)
    clock.hold('focus', false)
    await wait(10_000)
    clock.hold('menu', false)
    await wait(1000)
    exposure.finish(a, 'removed')
    expect(sent).toMatchObject([{ visible_ms: 4000, max_continuous_ms: 3000, primary_ms: 4000, exit_reason: 'removed' }])
  })

  it('가려진 동안만 떠 있던 글은 보내지 않고 본 횟수에도 넣지 않는다', async () => {
    const a = card(1)
    clock.hold('menu', true)
    show([a, 600])
    await wait(3000)
    exposure.pause()
    expect(sent).toEqual([])
    clock.hold('menu', false)
    exposure.resume()
    await wait(100)
    exposure.finish(a, 'navigate')
    expect(sent).toMatchObject([{ nth: 1, visible_ms: 100 }])
  })

  it('입력이 없으면 마지막 입력 뒤 60초까지만 인정한다', async () => {
    const a = card(1)
    show([a, 600])
    await wait(10_000)
    clock.touch()
    await wait(300_000)
    clock.touch()
    await wait(5000)
    exposure.finish(a, 'navigate')
    expect(sent).toMatchObject([{ visible_ms: 75_000, max_continuous_ms: 70_000, primary_ms: 75_000 }])
  })

  it('4. 다시 보면 새 노출이고, 0.5초 안에 돌아오면 같은 노출이다', async () => {
    const a = card(1)
    show([a, 600])
    await wait(1000)
    show([a, 100])
    await wait(400)
    show([a, 600])
    await wait(2000)
    show([a, 0])
    await wait(600)
    show([a, 600])
    await wait(700)
    show([a, 0])
    await wait(600)
    expect(sent).toMatchObject([
      { nth: 1, visible_ms: 3000, max_continuous_ms: 2000 },
      { nth: 2, visible_ms: 700 },
    ])
  })

  it('13. 화면보다 긴 글도 재고, 함께 보이면 더 크게 보인 글을 구분한다', async () => {
    const [long, short] = [card(1, 4000), card(2, 500)]
    show([long, 800])
    await wait(4000)
    show([long, 420], [short, 380])
    await wait(1000)
    show([long, 300], [short, 500])
    await wait(2000)
    exposure.clear()
    expect(sent).toMatchObject([
      { post_id: 1, visible_ms: 5000, primary_ms: 5000, max_ratio: 0.2, exit_reason: 'scroll' },
      { post_id: 2, visible_ms: 3000, primary_ms: 2000, exit_reason: 'navigate' },
    ])
    expect(watched.size).toBe(0)
  })
})

describe('광고', () => {
  let clock, exposure, sent, look

  beforeEach(() => {
    vi.stubGlobal('IntersectionObserver', class {
      constructor(callback) { look = callback }
      observe() {}
      unobserve() {}
    })
    sent = []
    clock = createClock()
    const visit = createVisit(memory())
    exposure = createExposure({ clock, send: (type, payload) => sent.push({ type, ...payload }), countView: visit.countView })
  })
  const add = (token, creative_id = 31) => {
    const element = {}
    exposure.add(element, () => ({ ad: { token, creative_id }, surface: 'home_latest', position: 5 }))
    return element
  }
  const show = (target, ratio, [width, height] = [375, 600]) => look([{
    target, isIntersecting: ratio > 0, intersectionRatio: ratio, boundingClientRect: { width, height },
    intersectionRect: { width, height: height * ratio }, rootBounds: { height: SCREEN },
  }])
  const types = () => sent.map(event => event.type)

  it('5. 0.6초씩 두 번은 유효 노출이 아니고 보인 시간은 더한다', async () => {
    const ad = add('t1')
    for (let n = 0; n < 2; n++) {
      show(ad, 1)
      await wait(600)
      show(ad, 0)
      await wait(400)
    }
    await wait(500)
    expect(sent).toMatchObject([{ type: 'ad.exposed', impression_token: 't1', nth: 1, visible_ms: 1200, max_continuous_ms: 600 }])
    expect(sent[0]).not.toHaveProperty('post_id')
    expect(sent[0]).not.toHaveProperty('impression_id')
  })

  it('6. 1초를 채우는 순간 유효 노출을 한 번만 보낸다', async () => {
    const ad = add('t1')
    show(ad, 0.6)
    await wait(999)
    expect(sent).toEqual([])
    await wait(1)
    expect(sent).toEqual([{ type: 'ad.viewed', impression_token: 't1', visible_ms: 1000 }])
    await wait(500)
    show(ad, 0)
    await wait(600)
    show(ad, 1)
    await wait(2000)
    exposure.finish(ad, 'navigate')
    // 목록을 되살려 카드가 새로 만들어져도 같은 광고면 다시 보내지 않는다.
    show(add('t1'), 1)
    await wait(2000)
    exposure.clear()
    expect(types()).toEqual(['ad.viewed', 'ad.exposed', 'ad.exposed', 'ad.exposed'])
    expect(sent.slice(1).map(event => event.nth)).toEqual([1, 2, 3])
  })

  it('메뉴에 가린 동안은 유효 노출이 되지 않는다', async () => {
    const ad = add('t1')
    show(ad, 1)
    await wait(700)
    clock.hold('menu', true)
    await wait(5000)
    clock.hold('menu', false)
    await wait(900)
    expect(sent).toEqual([])
    await wait(100)
    expect(types()).toEqual(['ad.viewed'])
  })

  it('작은 광고는 절반, 큰 광고는 30%가 보여야 한다', async () => {
    show(add('small'), 0.45)
    show(add('large'), 0.3, [470, 600])
    await wait(1500)
    exposure.clear()
    expect(sent.map(event => event.impression_token)).toEqual(['large', 'large'])
  })
})

describe('보내기', () => {
  let queue, calls, answer
  beforeEach(() => {
    calls = []
    answer = () => 202
    vi.stubGlobal('navigator', { userAgent: 'Mozilla/5.0 (Linux; Android 15) Mobile' })
    vi.stubGlobal('fetch', async (url, options) => {
      calls.push({ url, keepalive: options.keepalive, ...JSON.parse(options.body) })
      return { status: answer(calls.length) }
    })
    queue = createQueue({ visitId: () => 'visit-1' })
  })
  const push = count => { for (let n = 0; n < count; n++) queue.push('post.viewed', { post_id: n }) }
  const ids = call => call.events.map(event => event.event_id)

  it('30초마다 모아서, 20건이 되면 바로 보낸다', async () => {
    push(3)
    await wait(29_000)
    expect(calls).toHaveLength(0)
    await wait(1000)
    expect(calls).toMatchObject([{ url: '/api/events', keepalive: true, session_id: 'visit-1', device: 'mobile' }])
    expect(calls[0].events).toHaveLength(3)
    push(20)
    await wait(0)
    expect(calls[1].events).toHaveLength(20)
    await wait(60_000)
    expect(calls).toHaveLength(2)
  })

  it('10. 탭을 떠날 때 남은 것을 모두 보낸다', async () => {
    push(19)
    await queue.flush()
    expect(calls.map(call => call.events.length)).toEqual([19])
    await wait(60_000)
    expect(calls).toHaveLength(1)
  })

  it('11·15. 실패하면 같은 번호로 3번 다시 보내고 버린다', async () => {
    answer = n => { if (n % 2) throw new TypeError('offline'); return 503 }
    push(2)
    await wait(30_000 + 5_000 + 15_000 + 45_000)
    expect(calls).toHaveLength(4)
    expect(new Set(calls.map(call => ids(call).join())).size).toBe(1)
    await wait(300_000)
    expect(calls).toHaveLength(4)
    answer = () => 202
    push(1)
    await wait(30_000)
    expect(calls[4].events).toHaveLength(1)
  })

  it('장애 중에 20건이 넘어도 서두르지 않고, 200건까지만 모은다', async () => {
    answer = () => 503
    push(20)
    await wait(0)
    push(230)
    await wait(4000)
    expect(calls).toHaveLength(1)
    answer = () => 202
    await wait(60_000)
    expect(calls.slice(1).flatMap(ids)).toHaveLength(200)
  })

  it('4xx는 다시 보내지 않는다', async () => {
    answer = () => 422
    push(1)
    await wait(200_000)
    expect(calls).toHaveLength(1)
  })

  it('이용 단위가 바뀌면 나눠서 보낸다', async () => {
    let visit = 'visit-1'
    queue = createQueue({ visitId: () => visit })
    push(2)
    visit = 'visit-2'
    push(1)
    await queue.flush()
    expect(calls.map(call => [call.session_id, call.events.length])).toEqual([['visit-1', 2], ['visit-2', 1]])
  })
})

it('이용 단위는 새로고침해도 이어지고 30분 동안 쓰지 않으면 바뀐다', () => {
  const store = memory()
  let now = 0
  const visit = createVisit(store, () => now)
  const first = visit.id()
  expect([visit.countView(7), visit.countView(7), visit.countView(8)]).toEqual([1, 2, 1])
  now += 29 * 60_000
  const reloaded = createVisit(store, () => now)
  expect([reloaded.id(), reloaded.countView(7)]).toEqual([first, 3])
  now += 31 * 60_000
  expect(reloaded.id()).not.toBe(first)
  expect(reloaded.countView(7)).toBe(1)
  store.setItem('tmi.visit.v1', '깨진 값')
  expect(createVisit(store, () => now).countView(7)).toBe(1)
})

it('게시물 종류를 목록과 상세에서 똑같이 정한다', () => {
  expect(contentType({ thumbnail_kind: 'video' })).toBe('video')
  expect(contentType({ media: [{ kind: 'image' }, { kind: 'video' }] })).toBe('video')
  expect(contentType({ thumbnail_kind: 'image' })).toBe('image')
  expect(contentType({ thumbnail_kind: null, media: [] })).toBe('text')
})

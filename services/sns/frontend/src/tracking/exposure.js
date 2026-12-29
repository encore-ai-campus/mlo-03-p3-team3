import { AD_LARGE_PX, AD_LARGE_RATIO, AD_RATIO, AD_VIEW_MS, GAP_MS, MAX_MS, MIN_VISIBLE } from './config'
import { createMeter } from './video'

// 화면보다 몇 배 긴 글도 화면 절반을 채우는 순간을 놓치지 않게 촘촘히 나눈다.
const THRESHOLDS = Array.from({ length: 51 }, (_, i) => i / 50)
// 광고는 업계 기준을 따라 화면보다 긴 경우를 따로 봐 주지 않는다.
function adInView({ boundingClientRect: { width, height }, intersectionRatio }) {
  return intersectionRatio >= (width * height >= AD_LARGE_PX ? AD_LARGE_RATIO : AD_RATIO)
}
const millis = value => Math.min(MAX_MS, Math.round(value))

// 관찰자 하나로 모든 게시물의 보인 시간을 잰다. 보이는 상태가 바뀔 때 시계의 차이만 더한다.
export function createExposure({ clock, send, countView, uuid = () => crypto.randomUUID() }) {
  const cards = new Map()
  // 유효 노출을 이미 보낸 광고. 같은 광고를 다시 봐도 한 번만 보낸다.
  const viewedAds = new Set()
  // 함께 보이는 글 가운데 가장 크게 보이는 글
  let main = null
  let mainFrom = 0
  const observer = new IntersectionObserver(entries => {
    entries.forEach(look)
    pickMain()
  }, { threshold: THRESHOLDS })
  clock.onBreak(() => cards.forEach(settle))

  function look(entry) {
    const card = cards.get(entry.target)
    if (!card) return
    const { width, height } = entry.intersectionRect
    const screen = entry.rootBounds?.height ?? window.innerHeight
    card.area = width * height
    card.ratio = entry.intersectionRatio
    const enough = card.ad ? adInView(entry) : card.ratio >= MIN_VISIBLE || height >= screen * MIN_VISIBLE
    const inView = entry.isIntersecting && enough
    if (inView && !card.inView) enter(card)
    else if (!inView && card.inView) leave(card)
    if (inView && card.shown) card.shown.ratio = Math.max(card.shown.ratio, card.ratio)
  }
  function enter(card) {
    card.inView = true
    clearTimeout(card.leaving)
    card.shown ??= { ...card.describe(), ms: 0, longest: 0, primary: 0, ratio: card.ratio, started_at: new Date().toISOString() }
    card.shown.from = clock.time()
    card.meters.forEach(meter => meter.mark())
    checkAd(card)
  }
  // 기준 시간을 채우는 순간 보내려고 남은 시간만큼 기다렸다 다시 본다. 시계가 멈춰 있으면 채워지지 않는다.
  function checkAd(card) {
    clearTimeout(card.checking)
    if (!card.ad || viewedAds.has(card.ad) || !card.shown || card.shown.from === null) return
    const ms = clock.time() - card.shown.from
    if (ms < AD_VIEW_MS) {
      card.checking = setTimeout(() => checkAd(card), AD_VIEW_MS - ms)
      return
    }
    viewedAds.add(card.ad)
    send('ad.viewed', { impression_token: card.ad, visible_ms: millis(ms) })
  }
  function leave(card) {
    settle(card)
    card.inView = false
    // 탭을 떠나 있는 동안 화면에서 벗어났으면 이미 보냈다.
    if (!card.shown) return
    card.shown.from = null
    card.leaving = setTimeout(() => close(card, 'scroll'), GAP_MS)
  }
  // 끊기지 않고 본 구간 하나를 마무리한다.
  function settle(card) {
    const { shown } = card
    if (!shown || shown.from === null) return
    checkAd(card)
    const time = clock.time()
    shown.longest = Math.max(shown.longest, time - shown.from)
    shown.ms += time - shown.from
    shown.from = time
    card.meters.forEach(meter => meter.step())
  }
  function setMain(card) {
    const time = clock.time()
    if (main?.shown) main.shown.primary += time - mainFrom
    main = card
    mainFrom = time
  }
  function pickMain() {
    let best = null
    cards.forEach(card => {
      if (card.inView && card.shown && card.area > (best?.area ?? 0)) best = card
    })
    if (best !== main) setMain(best)
  }
  function close(card, reason) {
    clearTimeout(card.leaving)
    if (!card.shown) return
    settle(card)
    if (main === card) setMain(null)
    const { ad, post_id, content_type, feed_request_id, started_at, surface, position, ms, longest, primary, ratio } = card.shown
    const impression_id = card.id
    const videos = card.meters.map(meter => meter.report()).filter(Boolean)
    card.shown = null
    card.id = uuid()
    // 화면을 벗어나도 재생 중인 동영상은 다시 보일 때 새 노출로 이어서 잰다.
    card.meters = card.meters.filter(({ video }) => video.isConnected && !video.paused)
      .map(({ video }) => createMeter(video, clock, 1))
    const visible_ms = millis(ms)
    // 메뉴에 가려져 있었거나 다른 창을 쓰던 동안만 떠 있던 글은 본 것이 아니다.
    if (!visible_ms) return
    const seen = {
      surface, position,
      nth: countView(ad ? 'ad' + ad.creative_id : post_id),
      visible_ms,
      max_continuous_ms: Math.min(visible_ms, millis(longest)),
      primary_ms: Math.min(visible_ms, millis(primary)),
      max_ratio: Math.min(1, Math.round(ratio * 100) / 100),
      exit_reason: reason,
    }
    if (ad) return send('ad.exposed', { impression_token: ad.token, ...seen })
    send('post.exposed', { impression_id, post_id, content_type, ...feed_request_id && { feed_request_id }, started_at, ...seen })
    videos.forEach(video => send('video.watched', { impression_id, post_id, surface, ...video }))
  }
  function finish(element, reason) {
    const card = cards.get(element)
    if (!card) return
    close(card, card.inView ? reason : 'scroll')
    observer.unobserve(element)
    cards.delete(element)
    pickMain()
  }
  return {
    // describe()는 보이기 시작할 때 읽는다. 돌려주는 값은 이번 노출의 번호다.
    add(element, describe) {
      const card = { id: uuid(), describe, ad: describe().ad?.token, checking: 0, inView: false, area: 0, ratio: 0, shown: null, leaving: 0, meters: [] }
      cards.set(element, card)
      observer.observe(element)
      return card.id
    },
    finish,
    // 지금 보이는 노출의 번호. 보이지 않으면 기록에 남을 노출이 없다.
    current(element) {
      const card = cards.get(element)
      return card?.shown ? card.id : undefined
    },
    // 재생 이벤트는 위로 올라오지 않으므로 문서에서 먼저 받아 어느 게시물의 것인지 찾는다.
    media({ type, target }) {
      const card = cards.get(target.closest?.('article'))
      if (!card) return
      let meter = card.meters.find(({ video }) => video === target)
      if (!meter) {
        if (type !== 'play') return
        meter = createMeter(target, clock, 0)
        card.meters.push(meter)
      }
      const counting = card.inView && !!card.shown
      // 재생 중에는 손을 대지 않아도 보고 있는 것으로 센다.
      if (type === 'timeupdate' && counting) clock.touch()
      meter.handle(type, counting)
    },
    // 탭을 떠나면 돌아올지 알 수 없어 여기까지 보낸다. 돌아오면 새 노출로 잰다.
    pause() {
      cards.forEach(card => close(card, card.inView ? 'hidden' : 'scroll'))
    },
    resume() {
      cards.forEach(card => { if (card.inView && !card.shown) enter(card) })
      pickMain()
    },
    clear() {
      [...cards.keys()].forEach(element => finish(element, 'navigate'))
    },
  }
}

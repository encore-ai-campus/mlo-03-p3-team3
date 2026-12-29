import { onBeforeUnmount, onMounted, watch } from 'vue'
import { tracking } from '../tracking'

// 상세는 첨부 전체를, 목록은 대표 하나만 받는다.
export function contentType(post) {
  const kinds = (post.media || []).map(media => media.kind).concat(post.thumbnail_kind || [])
  return ['video', 'image'].find(kind => kinds.includes(kind)) || 'text'
}

// 목록에서 방금 누른 글. 그 글의 상세가 열리면 어느 노출에서 왔는지 남긴다.
const OPEN_MS = 30_000
let opened = null

// 게시물이 보인 시간을 잰다. end는 글을 지우거나 차단해서 사라질 때 이유를 알린다.
export function useExposure(element, describe) {
  const current = () => tracking()?.exposure.current(element.value)
  return {
    end: observe(element, describe, (tracker, impression_id) => {
      const { surface, post_id } = describe()
      if (surface !== 'post_detail') return
      const from = opened?.post_id === post_id && Date.now() - opened.at < OPEN_MS ? opened.impression_id : undefined
      opened = null
      tracker.queue.push('post.viewed', { impression_id, post_id, ...from && { from_impression_id: from } })
    }),
    current,
    open() {
      const { post_id } = describe()
      opened = { post_id, impression_id: current(), at: Date.now() }
    },
  }
}

// 광고가 보인 시간과 누른 것을 잰다. 광고 번호는 서버가 노출 토큰에서 읽는다.
export function useAdExposure(element, describe) {
  return {
    end: observe(element, describe),
    click: () => tracking()?.queue.push('ad.clicked', { impression_token: describe().ad.token }),
  }
}

function observe(element, describe, started = () => {}) {
  const tracker = tracking()
  if (!tracker) return () => {}
  let card = null
  const finish = reason => {
    if (card) tracker.exposure.finish(card, reason)
    card = null
  }
  onMounted(() => {
    card = element.value
    if (!card) return
    const impression_id = tracker.exposure.add(card, describe)
    started(tracker, impression_id)
  })
  onBeforeUnmount(() => finish('navigate'))
  return finish
}

// 메뉴나 패널이 게시물을 가린 동안 시간을 멈춘다. 브라우저는 가려진 것을 알려 주지 않는다.
export function useCover(open = () => true) {
  const clock = tracking()?.clock
  if (!clock) return
  const reason = Symbol('cover')
  watch(open, on => clock.hold(reason, !!on), { immediate: true })
  onBeforeUnmount(() => clock.hold(reason, false))
}

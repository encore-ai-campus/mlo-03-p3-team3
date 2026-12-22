import { onUnmounted, ref, watch } from 'vue'

// 목록 끝 표시(sentinel)가 화면 가까이 오면 다음 쪽을 불러온다. "더 보기" 버튼 대신 쓰는 무한 스크롤.
// more()는 이미 불러오는 중이거나 다음 쪽이 없으면 아무것도 하지 않아야 한다.
// busy(불러오는 중 ref)를 주면, 한 쪽을 다 불러온 뒤에도 끝 표시가 여전히 보일 때 이어서 불러온다.
export function useInfiniteScroll(more, busy = null, margin = '600px') {
  const sentinel = ref(null)
  const supported = typeof IntersectionObserver !== 'undefined'
  const observer = supported
    ? new IntersectionObserver(entries => { if (entries.some(entry => entry.isIntersecting)) more() },
      { rootMargin: `${margin} 0px` })
    : null
  watch(sentinel, (element, previous) => {
    if (previous) observer?.unobserve(previous)
    if (element) observer?.observe(element)
  }, { flush: 'post' })
  if (busy) {
    // 다시 관찰을 시작하면 브라우저가 현재 보이는지 한 번 더 알려 준다.
    watch(busy, value => {
      if (value || !sentinel.value || !observer) return
      observer.unobserve(sentinel.value)
      observer.observe(sentinel.value)
    }, { flush: 'post' })
  }
  onUnmounted(() => observer?.disconnect())
  return { sentinel, supported }
}

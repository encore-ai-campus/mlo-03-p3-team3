import { nextTick, ref } from 'vue'

export const pageStatus = ref('')
let current
let collecting
let timer

export function clearPageLoad() {
  clearTimeout(timer)
  current = collecting = null
  pageStatus.value = ''
}

// 화면 전환 렌더링까지만 조회를 모아 주기적인 갱신은 제외한다.
export function beginPageLoad() {
  clearPageLoad()
  const page = { pending: 0 }
  current = collecting = page
  nextTick(() => {
    if (collecting === page) collecting = null
  })
  timer = setTimeout(() => {
    if (page.pending && !pageStatus.value) pageStatus.value = 'loading'
  }, 300)
}

export async function trackPageRead(send) {
  const page = collecting
  if (!page) return send()
  page.pending++
  try {
    return await send(AbortSignal.timeout(15000))
  } catch (error) {
    if (page === current && error.name !== 'AbortError' && (!error.status || error.status >= 500)) {
      pageStatus.value = 'failed'
    }
    throw error
  } finally {
    page.pending--
    if (page === current && !page.pending && pageStatus.value === 'loading') pageStatus.value = ''
  }
}

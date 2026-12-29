import { nextTick, ref } from 'vue'

// 불러오는 동안은 각 화면의 스켈레톤이 보여 주고, 여기서는 연결 실패만 알린다.
export const pageStatus = ref('')
let current
let collecting

export function clearPageLoad() {
  current = collecting = null
  pageStatus.value = ''
}

// 화면 전환 렌더링까지만 조회를 모아 주기적인 갱신은 제외한다.
export function beginPageLoad() {
  clearPageLoad()
  const page = {}
  current = collecting = page
  nextTick(() => {
    if (collecting === page) collecting = null
  })
}

export async function trackPageRead(send) {
  const page = collecting
  if (!page) return send()
  try {
    return await send(AbortSignal.timeout(15000))
  } catch (error) {
    if (page === current && error.name !== 'AbortError' && (!error.status || error.status >= 500)) {
      pageStatus.value = 'failed'
    }
    throw error
  }
}

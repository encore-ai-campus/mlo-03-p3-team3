// 행동 측정 기준값 (docs/design/behavior-events.md §4). 업계 표준이 아니라 처음 써 보는 값이다.

// 운영에서는 Kafka가 준비된 뒤에 켠다. 먼저 켜면 누가 무엇을 봤는지가 서버 로그에 남는다.
export const ENABLED = import.meta.env.DEV

export const MIN_VISIBLE = 0.5 // 게시물의 절반, 또는 화면 높이의 절반
export const GAP_MS = 500 // 이 안에 다시 보이면 같은 노출
export const IDLE_MS = 60_000 // 입력이 없으면 여기까지만 인정
export const MAX_MS = 3_600_000 // 서버가 받는 가장 긴 시간

export const BATCH = 20
export const SEND_MS = 30_000
export const RETRY_MS = [5_000, 15_000, 45_000]
export const MAX_WAITING = 200
export const VISIT_MS = 30 * 60_000
export const LOGOUT_WAIT_MS = 1_000

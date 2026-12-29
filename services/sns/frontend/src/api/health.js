export async function getHealth() {
  const response = await fetch('/api/health', {
    cache: 'no-store',
    signal: AbortSignal.timeout(5000),
  })

  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`)
  }

  const health = await response.json()
  if (health?.status !== 'ok' || typeof health.server !== 'string' || !health.server.trim()) {
    throw new Error('헬스 체크 응답 형식 오류')
  }

  return health
}

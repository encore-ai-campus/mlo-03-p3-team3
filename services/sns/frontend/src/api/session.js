export function loginEmail(value, dev = import.meta.env.DEV) {
  const id = value.trim()
  return dev && id === 'admin' ? 'admin@demo.test' : id
}

export function api(path, options = {}) {
  if (options.method && options.method !== 'GET') return send(path, options)
  const timeout = AbortSignal.timeout(15000)
  return send(path, { ...options, signal: options.signal ? AbortSignal.any([timeout, options.signal]) : timeout })
}

// 연결이 끊기거나 시간이 넘으면 브라우저가 영어 문구를 준다. 화면이 스스로 취소한 조회(AbortError)는 그대로 둔다.
function connectionError(error) {
  return error.name === 'AbortError' ? error : new Error('연결하지 못했어요. 인터넷 연결을 확인해 주세요.', { cause: error })
}

async function send(path, { method = 'GET', body, key, signal, headers: extra }) {
  const headers = { ...extra }
  const multipart = body instanceof FormData
  if (body && !multipart) headers['Content-Type'] = 'application/json'
  if (key) headers['Idempotency-Key'] = key
  const response = await fetch('/api/' + path, {
    method, credentials: 'same-origin', headers, body: multipart ? body : JSON.stringify(body), signal, cache: 'no-store',
  }).catch(error => { throw connectionError(error) })
  if (response.status === 204) return null
  const data = await response.json().catch(() => null)
  if (signal?.aborted) throw connectionError(signal.reason)
  if (!response.ok) {
    const fallback = response.status === 422 ? '입력 내용을 확인해 주세요.' : '요청을 처리하지 못했습니다.'
    const error = new Error(typeof data?.detail === 'string' ? data.detail : fallback)
    error.status = response.status
    throw error
  }
  return data
}

export function login(id, password) {
  return api('auth/login', { method: 'POST', body: { email: loginEmail(id), password } })
}

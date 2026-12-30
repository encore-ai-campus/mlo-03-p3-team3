export function loginEmail(value, dev = import.meta.env.DEV) {
  const id = value.trim()
  return dev && id === 'admin' ? 'admin@demo.test' : id
}

export function landing(role) {
  return ['admin', 'operator', 'analyst'].includes(role) ? '/admin' : '/'
}

export async function api(path, { method = 'GET', body, key, signal } = {}) {
  const headers = {}
  const multipart = body instanceof FormData
  if (body && !multipart) headers['Content-Type'] = 'application/json'
  if (key) headers['Idempotency-Key'] = key
  const response = await fetch('/api/' + path, {
    method, credentials: 'same-origin', headers, body: multipart ? body : JSON.stringify(body), signal, cache: 'no-store',
  })
  if(response.ok && method!=='GET' && path.startsWith('admin/')){
    window.dispatchEvent(new Event('admin-changed'))
  }
  if (response.status === 204) return null
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const fallback = response.status === 422 ? '입력 내용을 확인해 주세요.' : '요청을 처리하지 못했습니다.'
    const error = new Error(typeof data?.detail === 'string' ? data.detail : fallback)
    error.status = response.status
    error.code = data?.code
    if (response.status === 401 && path.startsWith('admin/')) {
      window.dispatchEvent(new Event('admin-expired'))
    }
    throw error
  }
  return data
}

export function login(id, password) {
  return api('auth/login', { method: 'POST', body: { email: loginEmail(id), password } })
}

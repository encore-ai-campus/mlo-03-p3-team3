async function request(path, options) {
  const response = await fetch('/api/' + path, options)
  if (response.status === 204) return null
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const error = new Error(data?.detail ?? '요청을 처리하지 못했습니다.')
    error.status = response.status
    throw error
  }
  return data
}

export function campaigns() {
  return request('advertiser/campaigns')
}

export function login(email, password) {
  return request('auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  })
}

export function logout() {
  return request('auth/logout', { method: 'POST' })
}

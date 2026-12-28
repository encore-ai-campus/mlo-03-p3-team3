async function request(path, options) {
  const response = await fetch('/api/' + path, options)
  if (response.status === 204) return null
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : '요청을 처리하지 못했습니다.'
    const error = new Error(detail)
    error.status = response.status
    error.code = data?.code
    throw error
  }
  return data
}

export function campaigns() {
  return request('advertiser/campaigns')
}

export function campaign(id) {
  return request('advertiser/campaigns/' + id)
}

export function reports(from, to) {
  return request('advertiser/reports?' + new URLSearchParams({ from, to }))
}

export function summary(days) {
  return request('advertiser/summary?days=' + days)
}

export function changeState(id, step) {
  return request(`advertiser/campaigns/${id}/${step}`, { method: 'POST' })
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

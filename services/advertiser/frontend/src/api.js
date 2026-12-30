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

const send = (method, path, body) => request(path, {
  method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
})
const query = params => '?' + new URLSearchParams(Object.entries(params).filter(([, value]) => value))

export const campaigns = () => request('advertiser/campaigns?size=100')
export const campaign = id => request('advertiser/campaigns/' + id)
export const createCampaign = body => send('POST', 'advertiser/campaigns', body)
export const editCampaign = (id, body) => send('PATCH', 'advertiser/campaigns/' + id, body)
// step: submit, pause, resume, end
export const changeState = (id, step) => request(`advertiser/campaigns/${id}/${step}`, { method: 'POST' })

export const targetingOptions = () => request('advertiser/targeting/options')
export const findTags = q => request('advertiser/targeting/tags' + query({ q }))
export const createGroup = (campaignId, body) => send('POST', `advertiser/campaigns/${campaignId}/groups`, body)
export const editGroup = (id, body) => send('PATCH', 'advertiser/ad-groups/' + id, body)
export const createCreative = (groupId, body) => send('POST', `advertiser/ad-groups/${groupId}/creatives`, body)
export const editCreative = (id, body) => send('PATCH', 'advertiser/ad-creatives/' + id, body)
export async function groupsWithCreatives(campaignId) {
  const { items } = await request(`advertiser/campaigns/${campaignId}/groups`)
  return Promise.all(items.map(async group => ({
    ...group, creatives: (await request(`advertiser/ad-groups/${group.group_id}/creatives`)).items,
  })))
}
// 그 사이트의 제목·설명·대표 사진. 찾지 못한 항목은 비어 있다.
export const linkPreview = url => send('POST', 'advertiser/link-preview', { url })
export function uploadImage(file) {
  const body = new FormData()
  body.append('file', file)
  return request('advertiser/media', { method: 'POST', body })
}

export const reports = params => request('advertiser/reports' + query(params))
export const insights = params => request('advertiser/reports/insights' + query(params))
export const dashboard = days => request('advertiser/dashboard?days=' + days)
export const billing = () => request('advertiser/billing/summary')
export const transactions = params => request('advertiser/billing/transactions' + query(params))
export const profile = () => request('advertiser/profile')
export const editProfile = body => send('PATCH', 'advertiser/profile', body)

export const changePassword = (current, next) =>
  send('PATCH', 'me/password', { current_password: current, new_password: next })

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

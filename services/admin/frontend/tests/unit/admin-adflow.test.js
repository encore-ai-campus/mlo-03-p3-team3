import { createSSRApp, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it, vi } from 'vitest'
import { useSubmit } from '../../src/api/admin/submit'
import AdFlow from '../../src/components/admin/AdFlow.vue'
import { approveCampaigns, approveCreatives, deliveryCheck, flowStep } from '../../src/views/admin/ads'

const creative = (id, review_status) => ({
  id, version: 1, review_status, enabled: true, headline: '소재 ' + id, body: '문구', image_url: null, landing_url: 'https://example.com/' + id,
  advertiser_name: '소담', advertiser_handle: 'sodam', use_interest: false, days: 7, created_at: '2026-12-30T00:00:00Z', detected: [],
})
const campaign = (more = {}, creatives = [creative(1, 'pending')]) => ({
  id: 5, advertiser_id: 9, name: '겨울 원두', advertiser_name: '소담', advertiser_handle: 'sodam', review_status: 'PENDING', delivery_status: 'NOT_STARTED',
  starts_at: '2026-12-30T00:00:00Z', ends_at: '2027-01-30T00:00:00Z', daily_budget: 10000, total_budget: 100000, bid_amount: 100,
  delivery_reasons: [], low_balance: false, groups: [{ id: 1, name: '그룹', status: 'active', targets: [], creatives }], ...more,
})
const failure = (message, status) => Object.assign(new Error(message), { status })

it('소재 심사, 캠페인 승인, 크레딧, 송출 확인 순서로 한 단계씩 열린다', () => {
  expect(flowStep(campaign())).toBe('creative')
  expect(flowStep(campaign({}, [creative(1, 'approved')]))).toBe('campaign')
  expect(flowStep(campaign({ review_status: 'APPROVED', delivery_status: 'EXHAUSTED', low_balance: true, delivery_reasons: ['광고주 잔액 부족'] }, [creative(1, 'approved')]))).toBe('credit')
  expect(flowStep(campaign({ review_status: 'APPROVED', delivery_status: 'ACTIVE' }, [creative(1, 'approved')]))).toBe('delivery')
  // 마지막 소재를 반려하면 서버가 캠페인도 반려한다. 더 열 단계가 없다.
  expect(flowStep(campaign({ review_status: 'REJECTED' }, [creative(1, 'rejected')]))).toBe('closed')
})

it('송출이 안 되면 막힌 이유와 풀 수 있는 단계를 알려 준다', () => {
  expect(deliveryCheck(campaign({ delivery_status: 'ACTIVE' }))).toMatchObject({ done: true, text: '송출 중', blocks: [] })
  expect(deliveryCheck(campaign({ delivery_status: 'ACTIVE', delivery_reasons: ['시간대별 예산 배분 대기'] })).done).toBe(true)
  expect(deliveryCheck(campaign({ delivery_status: 'NOT_STARTED' }), '1월 5일 09:00')).toMatchObject({ done: true, text: '시작 전 · 1월 5일 09:00에 시작합니다.' })
  const stuck = deliveryCheck(campaign({ delivery_status: 'EXHAUSTED', delivery_reasons: ['광고주 잔액 부족', '총예산 부족', '송출 가능한 승인 소재 없음'] }))
  expect(stuck.done).toBe(false)
  expect(stuck.blocks).toEqual([
    { reason: '광고주 잔액 부족', step: 'credit' }, { reason: '총예산 부족', step: null }, { reason: '송출 가능한 승인 소재 없음', step: 'creative' },
  ])
})

it('모두 승인에서 일부가 실패하면 성공한 것은 두고 실패한 것과 이유를 준다', async () => {
  const sent = []
  const send = async (path, options) => {
    sent.push([path, options.body])
    // 심사하는 동안 광고주가 내용을 바꾼 소재
    if (path.includes('/2/')) throw failure('심사하는 동안 내용이 바뀌었습니다. 다시 확인해 주세요.', 409)
  }
  const result = await approveCreatives([creative(1, 'pending'), creative(2, 'pending'), creative(3, 'pending')], send)
  expect(result.done.map(row => row.id)).toEqual([1, 3])
  expect(result.failed).toEqual([{ id: 2, name: '소재 2', version: 1, reason: '심사하는 동안 내용이 바뀌었습니다. 다시 확인해 주세요.' }])
  // 본 버전을 함께 보내고, 한 건씩 따로 보낸다.
  expect(sent).toHaveLength(3)
  expect(sent[0]).toEqual(['admin/ad-creatives/1/review', { decision: 'approved', review_version: 1, reason: '' }])
})

it('목록에서 고른 캠페인은 소재 심사가 끝난 것만 승인한다', async () => {
  const detail = { 5: campaign({}, [creative(1, 'approved')]), 6: campaign({ id: 6 }, [creative(2, 'approved'), creative(3, 'pending')]), 7: campaign({ id: 7 }, [creative(4, 'approved')]) }
  const patched = []
  const send = async (path, options) => {
    const id = Number(path.split('/')[2])
    if (!options) return detail[id]
    if (id === 7) throw failure('집행 기간이 지나 승인할 수 없습니다.', 409)
    patched.push(id)
  }
  const result = await approveCampaigns([{ id: 5, name: '가' }, { id: 6, name: '나' }, { id: 7, name: '다' }], send)
  expect(patched).toEqual([5])
  expect(result.done).toEqual([{ id: 5, name: '가' }])
  expect(result.failed).toEqual([
    { id: 6, name: '나', reason: '심사하지 않은 소재가 1개 있습니다.' }, { id: 7, name: '다', reason: '집행 기간이 지나 승인할 수 없습니다.' },
  ])
})

it('보내는 중에 한 번 더 눌러도 한 번만 보낸다', async () => {
  const { submit } = useSubmit()
  const work = vi.fn(() => new Promise(resolve => setTimeout(resolve, 5)))
  const [first, second] = await Promise.all([submit(work), submit(work)])
  expect(work).toHaveBeenCalledTimes(1)
  expect([first, second]).toEqual([true, false])
})

const render = (item, role) => {
  const app = createSSRApp(AdFlow, { item })
  app.provide('consoleRole', ref(role))
  return renderToString(app)
}
const short = campaign({ review_status: 'APPROVED', delivery_status: 'EXHAUSTED', low_balance: true, delivery_reasons: ['광고주 잔액 부족'] }, [creative(1, 'approved')])

it('크레딧을 줄 수 없는 사람에게는 지급 칸 대신 관리자에게 요청하라고 알린다', async () => {
  const html = await render(short, 'operator')
  expect(html).toContain('관리자에게 요청해 주세요')
  expect(html).not.toContain('가상 크레딧 지급')
  expect(await render(short, 'admin')).toContain('가상 크레딧 지급')
})

it('심사할 수 없는 광고관리자에게는 승인 단추를 보여 주지 않는다', async () => {
  const two = campaign({}, [creative(1, 'pending'), creative(2, 'pending')])
  const html = await render(two, 'ad_manager')
  expect(html).toContain('심사는 관리자와 운영자만 할 수 있습니다.')
  expect(html).not.toContain('모두 승인')
  expect(html).not.toContain('>승인</button>')
  expect(await render(two, 'operator')).toContain('>승인</button>')
})

it('소재 심사 단계에는 승인 단추보다 먼저 그림 자리, 문구, 연결 주소가 모두 보인다', async () => {
  const html = await render(campaign({}, [creative(1, 'pending'), creative(2, 'pending')]), 'operator')
  for (const text of ['소재 1', '소재 2', 'https://example.com/1', 'https://example.com/2']) expect(html.indexOf(text)).toBeGreaterThan(-1)
  expect(html.indexOf('https://example.com/2')).toBeLessThan(html.indexOf('대기 중인 소재 2개 모두 승인'))
  // 아직 열리지 않은 단계는 누를 수 없다.
  expect(html.match(/disabled/g).length).toBeGreaterThanOrEqual(3)
})

import { createSSRApp, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it, vi } from 'vitest'
import { useResource } from '../../src/api/admin/resource'
import Policies from '../../src/views/admin/pages/policies.vue'
import IncidentQueue from '../../src/components/admin/IncidentQueue.vue'

vi.mock('../../src/api/admin/resource', () => ({ useResource: vi.fn() }))

function mock(items) {
  useResource.mockReturnValue({ data: ref({items}), error: ref(''), busy: ref(false), reload: vi.fn() })
}

it('반복 검색 정책만 사용 중이면 수동 검사를 비활성화한다', async () => {
  mock([{ rule_code: 'N04', active: true }])
  const html = await renderToString(createSSRApp(Policies))
  expect(html).toContain('N04 · 반복 검색')
  expect(html).toMatch(/<button disabled[^>]*>활성 규칙 검사/)
  mock([{ rule_code: 'N04', active: true }, { rule_code: 'N02', active: true }])
  const other = await renderToString(createSSRApp(Policies))
  expect(other).not.toMatch(/<button disabled[^>]*>활성 규칙 검사/)
})

it('정책 화면에 실제 안전 배치 품질과 기준일을 표시한다', async () => {
  useResource.mockImplementation(path => ({
    data: ref(path()==='admin/policies'
      ? {items:[{rule_code:'N01',active:true}]}
      : {through:'2026-12-30',policies:{N01:{hits:8,incidents:3,actioned:2,dismissed:1}}}),
    error: ref(''), busy: ref(false), reload: vi.fn(),
  }))
  const html = await renderToString(createSSRApp(Policies))
  expect(html).toContain('안전 관제 배치 품질')
  expect(html).toContain('2026-12-30')
  expect(html).toContain('적중')
  expect([...html.matchAll(/<td[^>]*>(.*?)<\/td>/g)].slice(0,5).map(m=>m[1]))
    .toEqual(['N01 · 댓글 작성 빈도','8','3','2','1'])
})

it('안전 품질 조회 오류에 재시도 안내를 표시한다', async () => {
  useResource.mockImplementation(path => ({
    data: ref(path()==='admin/policies' ? {items:[]} : null),
    error: ref(path()==='admin/quality' ? '접근할 수 없습니다.' : ''),
    busy: ref(false), reload: vi.fn(),
  }))
  const html = await renderToString(createSSRApp(Policies))
  expect(html).toContain('접근할 수 없습니다.')
  expect(html).toContain('다시 시도')
})

it('이상 행동 대기열에 검색 사건을 표시하고 원문은 사용하지 않는다', async () => {
  mock([{ id: 7, rule: 'N04', severity: 'medium', status: 'open', evidence: '비공개' }])
  const html = await renderToString(createSSRApp(IncidentQueue, {source:'anomaly_rule'}))
  expect(html).toContain('N04 반복 검색 #7')
  expect(html).not.toContain('비공개')
})

it('광고 클릭률 사건과 정책을 구분해 표시한다', async () => {
  mock([{ id: 9, rule: 'N09', severity: 'high', status: 'open' }])
  expect(await renderToString(createSSRApp(IncidentQueue, {source:'anomaly_rule'}))).toContain('N09 광고 클릭률 #9')
  mock([{ rule_code: 'N09', active: true, threshold: 50, window_seconds: 86400 }])
  const html = await renderToString(createSSRApp(Policies))
  expect(html).toContain('N09 · 광고 클릭률')
  expect(html).toMatch(/<button disabled[^>]*>활성 규칙 검사/)
})

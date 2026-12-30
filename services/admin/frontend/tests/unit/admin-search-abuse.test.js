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

it('이상 행동 대기열에 검색 사건을 표시하고 원문은 사용하지 않는다', async () => {
  mock([{ id: 7, rule: 'N04', severity: 'medium', status: 'open', evidence: '비공개' }])
  const html = await renderToString(createSSRApp(IncidentQueue, {source:'anomaly_rule'}))
  expect(html).toContain('N04 반복 검색 #7')
  expect(html).not.toContain('비공개')
})

import { createSSRApp, ref } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { expect, it, vi } from 'vitest'
import { useResource } from '../../src/api/admin/resource'
import { refreshVersion } from '../../src/api/admin/filters'
import SearchConversion from '../../src/components/admin/SearchConversion.vue'

vi.mock('../../src/api/admin/resource', () => ({ useResource:vi.fn() }))

const record = {
  start:'2026-12-30T14:00Z', end:'2026-12-30T15:00Z', state:'final', hours:1, unmeasured:1,
  clicked:4, click_rate:50, latency:{ms_under_100:1,ms_100_299:2,ms_300_499:2,ms_500_plus:5,ms_unknown:0},
  stages:[
    {stage:'searches',count:10}, {stage:'results',count:8,rate:80,lost:2},
    {stage:'posts',count:2,rate:25,lost:6}, {stage:'views',count:1,rate:null,lost:null},
    {stage:'reactions',count:1,rate:100,lost:0},
  ],
}
async function render(current, error='') {
  useResource.mockReturnValue({
    data:ref({hours:1,current,previous:{state:'protected',hours:1}}),
    busy:ref(false), error:ref(error), reload:vi.fn(),
  })
  return renderToString(createSSRApp(SearchConversion))
}
it('검색 클릭률과 단계별 전환의 분모, 미측정과 이탈, 지연 분포를 구분한다', async()=>{
  const html=await render(record)
  const [url,tick]=useResource.mock.calls.at(-1)
  expect(url()).toContain('admin/keywords/conversion?')
  expect(url()).toContain('scope=all')
  expect(tick).toBe(refreshVersion)
  for (const item of ['정상 검색','10건','회원·태그 포함 클릭률','50%','게시글 클릭','전환 25%',
    '이탈 6건','전환 미측정','열람 연결 미측정 1건','좋아요·댓글','500ms 이상','5건','소수 보호']) {
    expect(html).toContain(item)
  }
})
it('미집계와 관찰 중, 조회 오류를 0%로 표시하지 않는다', async()=>{
  expect(await render({state:'missing',hours:0})).toContain('집계가 완료된 시간이 없습니다.')
  expect(await render({...record,pending:true,click_rate:null,state:'provisional'})).toContain('관찰 중')
  expect(await render(record,'error')).toContain('다시 시도')
})

it('소수 검색자가 있는 기간은 숨기고 누락된 시간은 따로 안내한다', async()=>{
  const hidden=await render({state:'protected',hours:1})
  expect(hidden).toContain('검색한 회원이 5명 미만인 시간')
  expect(hidden).not.toContain('회원·태그 포함 클릭률')
  expect(hidden).not.toContain('응답 시간 분포')
  expect(await render({...record,state:'partial'})).toContain('모든 지표가 집계된 시간만')
})

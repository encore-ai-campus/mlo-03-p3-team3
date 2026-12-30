import {createSSRApp, effectScope, nextTick, ref} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {expect, it, vi} from 'vitest'
import {useReport} from '../../src/api/admin/reports'
import {useResource} from '../../src/api/admin/resource'
import {refreshVersion, searchQuery} from '../../src/api/admin/filters'
import Search from '../../src/views/admin/pages/search.vue'
import SearchInterest from '../../src/components/admin/SearchInterest.vue'

vi.mock('../../src/api/admin/reports', () => ({useReport: vi.fn()}))
vi.mock('../../src/api/admin/resource', () => ({useResource: vi.fn()}))

const rows = ['축구','버스','첫눈'].map((word,i)=>({
  keyword_id:i+1,word,volume:80,raw_volume:110,hourly_peak:30,quality_state:'missing',empty:20,
  zero_rate:18.2,comparison_state:['insufficient','protected','missing'][i],
}))
const response = data => ({data:ref(data),busy:ref(false),error:ref(''),reload:vi.fn()})

it('순위는 회원별 분 단위로 표시하고 품질은 중복 제한 전 건수를 사용한다',async()=>{
  useReport.mockReturnValue(response({items:rows,available:true,ranking_state:'final',comparison_period_state:'provisional'}))
  useResource.mockReturnValue(response(null))
  const html = await renderToString(createSSRApp(Search))
  for (const label of ['기준 부족','소수 보호','비교 불가','110건','90건','분당 1건','비교 구간 잠정','시간당 최대 30명']) {
    expect(html).toContain(label)
  }
})

it('직전과 현재를 함께 정규화한 관심도와 미공개 이유를 표시한다',async()=>{
  useResource.mockReturnValue(response({
    terms:['버스','축구'],points:[
      {period:'previous',label:'12-27',values:[{state:'final',share:2,index:10},{state:'protected',share:null,index:null}]},
      {period:'current',label:'12-28',values:[{state:'provisional',share:6,index:30},{state:'final',share:20,index:100}]},
    ],
  }))
  const html=await renderToString(createSSRApp(SearchInterest,{items:rows,modelValue:[2,1,9]}))
  const [path]=useResource.mock.calls.at(-1)
  expect(path()).toBe('admin/keywords/interest?'+searchQuery.value+'&keyword_id=2&keyword_id=1')
  for (const text of ['소수 보호','잠정','6%','value="30"','value="100"']) expect(html).toContain(text)
  expect(html).not.toContain('null%')
})

it('신규 순위 표 설치 뒤 첫 집계 전에도 기존 검색량과 품질을 표시한다',async()=>{
  const items=[{word:'축구',volume:10,before:0,empty:2,zero_rate:20,quality_state:'missing'}]
  useReport.mockReturnValue(response({items,available:true,ranking_state:'uninitialized'}))
  const html=await renderToString(createSSRApp(Search))
  expect(html).toContain('가동 전')
  expect(html).toContain('검색 품질 · 축구')
  expect(html).not.toContain('검색 관심도')
})

it('같은 기간을 갱신하면 선택한 검색어 순서를 유지하고 관심도도 확정값으로 교체한다', async () => {
  useResource.mockReturnValue(response(null))
  await renderToString(createSSRApp(SearchInterest,{items:rows,modelValue:[2,1]}))
  const [path, tick, , keep] = useResource.mock.calls.at(-1)
  const {useResource: load} = await vi.importActual('../../src/api/admin/resource')
  const fetcher = vi.fn().mockResolvedValueOnce({state:'provisional'}).mockResolvedValueOnce({state:'final'})
  const scope = effectScope()
  try {
    const report = scope.run(() => load(path,tick,fetcher,keep))
    await nextTick()
    expect(report.data.value.state).toBe('provisional')
    refreshVersion.value++
    await nextTick()
    await nextTick()
    expect(fetcher.mock.calls.map(([url]) => url)).toEqual([path(),path()])
    expect(path()).toContain('&keyword_id=2&keyword_id=1')
    expect(report.data.value.state).toBe('final')
  } finally {
    scope.stop()
  }
})

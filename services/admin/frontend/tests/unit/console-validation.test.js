import {it,expect} from 'vitest'
import {groups,permitted,sectionFor} from '../../src/views/admin/sections'

const pages=Object.values(groups).flat()
const roles={
  operator:['overview','users','posts','reports','audit'],
  analyst:['overview','statistics'],
  admin:['overview','users','posts','reports','audit','statistics'],
}
it('관리자 메뉴 23개가 실제 화면과 일치한다',()=>{
  const files=Object.keys(import.meta.glob('../../src/views/admin/pages/*.vue'))
  expect(pages).toHaveLength(23)
  expect(files.map(file=>file.split('/').at(-1).replace('.vue','')).sort()).toEqual([...pages].sort())
})
it('권한이 없는 해시와 직접 입력은 운영 개요로 돌아간다',()=>{
  for(const [role,keys] of Object.entries(roles)){
    for(const page of pages){
      // 계정 성장 분석은 준비 신호('creators')가 없는 지금의 권한 응답에서는 누구도 열지 못한다.
      const allowed=page!=='creators' && (role==='admin' || (role==='analyst'?['overview','adreports',...groups['서비스 통계']]:
        ['overview','adoverview','adflow','ads','campaigns','users','audit','keywords',...groups['안전 관제']]).includes(page))
      expect(permitted(page,keys,role)).toBe(allowed)
      expect(sectionFor('#'+page,keys,role)).toBe(allowed?page:'overview')
    }
    expect(sectionFor('#__proto__',keys,role)).toBe('overview')
  }
})

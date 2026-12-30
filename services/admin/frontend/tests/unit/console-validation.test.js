import {it,expect} from 'vitest'
import {groups,permitted,sectionFor} from '../../src/views/admin/sections'

const pages=Object.values(groups).flat()
const roles={
  operator:['overview','users','posts','reports','audit'],
  analyst:['overview','statistics'],
  admin:['overview','users','posts','reports','audit','statistics'],
}
it('관리자 메뉴 22개가 실제 화면과 일치한다',()=>{
  const files=Object.keys(import.meta.glob('../../src/views/admin/pages/*.vue'))
  expect(pages).toHaveLength(22)
  expect(files.map(file=>file.split('/').at(-1).replace('.vue','')).sort()).toEqual([...pages].sort())
})
it('권한이 없는 해시와 직접 입력은 운영 개요로 돌아간다',()=>{
  for(const [role,keys] of Object.entries(roles)){
    for(const page of pages){
      const allowed=role==='admin' || (role==='analyst'?['overview','adreports',...groups['서비스 통계']]:
        ['overview','adoverview','ads','campaigns','users','audit','keywords','creators',...groups['안전 관제']]).includes(page)
      expect(permitted(page,keys,role)).toBe(allowed)
      expect(sectionFor('#'+page,keys,role)).toBe(allowed?page:'overview')
    }
    expect(sectionFor('#__proto__',keys,role)).toBe('overview')
  }
})

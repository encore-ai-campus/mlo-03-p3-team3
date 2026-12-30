import { expect,it } from 'vitest'
import { sectionFor, groups } from '../../src/views/admin/sections'
it('기존 주소와 세부 권한을 보존한다',()=>{
  expect(Object.values(groups).flat()).toHaveLength(22)
  expect(sectionFor('#content?period=7d',['statistics'])).toBe('content')
  expect(sectionFor('#posts',['posts'])).toBe('posts')
  expect(sectionFor('#policies',['audit'],'operator')).toBe('overview')
  expect(sectionFor('#appeals',['statistics'],'analyst')).toBe('overview')
})

it('운영자와 관리자만 감사 기록 권한으로 검색어 심사에 접근한다', () => {
  for (const role of ['admin', 'operator']) {
    expect(sectionFor('#keywords', ['audit'], role)).toBe('keywords')
    expect(sectionFor('#keywords', ['statistics'], role)).toBe('overview')
  }
  expect(sectionFor('#keywords', ['audit'], 'analyst')).toBe('overview')
})

it('계정 성장 분석은 서비스 통계 아래에 두고 모든 관제 역할이 연다', () => {
  expect(groups['서비스 통계']).toContain('creators')
  for (const role of ['admin', 'operator', 'analyst']) {
    expect(sectionFor('#creators?week=2026-12-21&author=1000', ['overview'], role)).toBe('creators')
  }
})

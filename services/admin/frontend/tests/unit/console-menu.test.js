import { expect,it } from 'vitest'
import { sectionFor, groups } from '../../src/views/admin/sections'
it('기존 주소와 세부 권한을 보존한다',()=>{
  expect(Object.values(groups).flat()).toHaveLength(13)
  expect(sectionFor('#content?period=7d',['statistics'])).toBe('content')
  expect(sectionFor('#posts',['posts'])).toBe('posts')
  expect(sectionFor('#policies',['audit'],'operator')).toBe('overview')
  expect(sectionFor('#appeals',['statistics'],'analyst')).toBe('overview')
})

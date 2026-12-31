import { afterEach, expect, it, vi } from 'vitest'
import { discovery } from '../../src/api/user'
import { activeMention, inlineTags, insertMention, splitLinks, splitMentions, splitTags } from '../../src/components/common/mention'
import { alertLink, alertText } from '../../src/views/notifications/group'

afterEach(() => vi.unstubAllGlobals())

const handles = text => splitMentions(text).filter(part => part.handle).map(part => part.handle)

it('본문에서 @아이디만 링크로 나누고 원문은 그대로 둔다', () => {
  expect(splitMentions('안녕 @minsu님\n@Jiwon_1 봐')).toEqual([
    { text: '안녕 ' }, { text: '@minsu', handle: 'minsu' }, { text: '님\n' },
    { text: '@Jiwon_1', handle: 'jiwon_1' }, { text: ' 봐' },
  ])
  expect(splitMentions('태그 없음')).toEqual([{ text: '태그 없음' }])
  expect(splitMentions('')).toEqual([])
  expect(splitMentions(undefined)).toEqual([])
})

// backend/tests/notifications/test_mentions.py의 test_find_handles와 같은 예시
it.each([
  ['@tester2 안녕', ['tester2']],
  ['안녕@tester2님, (@tester3)', ['tester2', 'tester3']],
  ['@Tester2', ['tester2']],
  ['mail@tester2.com https://example.com/@tester2', []],
  ['@ab @abcdefghijklmnopqrstu @@tester2 @', []],
])('서버와 같은 규칙으로 찾는다: %s', (text, expected) => {
  expect(handles(text)).toEqual(expected)
})

it('목록에서 줄인 글의 잘린 아이디는 다른 사람으로 연결하지 않는다', () => {
  expect(handles('@minsu 그리고 @jiwo…')).toEqual(['minsu'])
})

it('커서 바로 앞에서 입력 중인 @검색어를 찾는다', () => {
  expect(activeMention('안녕 @min', 7)).toEqual({ start: 3, query: 'min' })
  expect(activeMention('@민수', 3)).toEqual({ start: 0, query: '민수' })
  expect(activeMention('@min 뒤', 4)).toEqual({ start: 0, query: 'min' })
  expect(activeMention('@', 1)).toBe(null)
  expect(activeMention('@min ', 5)).toBe(null)
  expect(activeMention('mail@site', 9)).toBe(null)
})

it('고른 아이디를 넣고 커서를 그 뒤로 옮긴다', () => {
  expect(insertMention('안녕 @mi', 6, 3, 'minsu')).toEqual({ text: '안녕 @minsu ', caret: 10 })
  // 이미 띄어쓰기가 있으면 하나 더 넣지 않는다.
  expect(insertMention('@mi 같이', 3, 0, 'minsu')).toEqual({ text: '@minsu 같이', caret: 7 })
  // 단어 중간에서 고르면 남은 글자까지 바꾼다.
  expect(insertMention('@minabc 끝', 4, 0, 'minsu')).toEqual({ text: '@minsu 끝', caret: 7 })
})

it('자동 완성은 검색 통계에 남지 않는 회원 찾기로 요청한다', async () => {
  const fetch = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ items: [{ handle: 'minsu' }] }) })
  vi.stubGlobal('fetch', fetch)
  await expect(discovery.suggestPeople('min')).resolves.toEqual([{ handle: 'minsu' }])
  const url = new URL(fetch.mock.calls[0][0], 'http://localhost')
  expect(Object.fromEntries(url.searchParams)).toEqual({ q: 'min', scope: 'users', suggest: 'true', limit: '6' })
})

it('언급 알림은 문구를 보여 주고 게시물로 연결한다', () => {
  const alert = { type: 'mention', actor: { handle: 'minsu' }, group_count: 1, target_type: 'post', target_id: 7 }
  expect(alertText(alert)).toEqual({ who: 'minsu님', text: '회원님을 언급했어요.' })
  expect(alertLink(alert)).toBe('#/post/7')
})

const links = text => splitLinks(text).filter(part => part.href).map(part => [part.text, part.href])

it('소개글의 @아이디·#해시태그·웹 주소를 링크로 나누고 원문은 그대로 둔다', () => {
  const bio = '산책 @Minsu님 #한강_산책\nhttps://example.com/a?b=1#c 끝'
  expect(splitLinks(bio).map(part => part.text).join('')).toBe(bio)
  expect(splitLinks(bio).filter(part => part.href)).toEqual([
    { text: '@Minsu', href: '#/profile/minsu' },
    { text: '#한강_산책', href: '#/search/' + encodeURIComponent('#한강_산책') },
    { text: 'https://example.com/a?b=1#c', href: 'https://example.com/a?b=1#c', external: true },
  ])
  expect(splitLinks(undefined)).toEqual([])
})

it.each([
  ['#hu...', [['#hu', '#/search/%23hu']]],
  ['#a#b', [['#a', '#/search/%23a'], ['#b', '#/search/%23b']]],
  ['www.example.com.', [['www.example.com', 'https://www.example.com']]],
  ['(https://example.com)입니다', [['https://example.com', 'https://example.com']]],
  ['https://example.com/@tester2', [['https://example.com/@tester2', 'https://example.com/@tester2']]],
  ['mail@tester2.com # javascript:alert(1)', []],
])('소개글 링크 경계: %s', (text, expected) => {
  expect(links(text)).toEqual(expected)
})

it('본문의 #낱말 가운데 글의 태그로 저장된 것만 검색으로 잇는다', () => {
  expect(inlineTags('#Cafe 와 #원두')).toEqual(['cafe', '원두'])
  expect(splitTags('오늘 #Cafe 에서 #없는태그', ['cafe'])).toEqual([
    { text: '오늘 ' }, { text: '#Cafe', tag: 'cafe' }, { text: ' 에서 #없는태그' },
  ])
})

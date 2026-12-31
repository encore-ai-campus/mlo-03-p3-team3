// 사람 태그(@아이디) 규칙. 알림을 보내는 SNS 백엔드의 tmi_sns/modules/notifications/mentions.py와 같아야 한다.
// 이메일·주소 속 @는 태그가 아니다. 목록에서 줄인 글 끝의 잘린 아이디(@min…)도 연결하지 않는다.
const MENTION = /(?<![A-Za-z0-9_.+\-/@])@([A-Za-z0-9_]{3,20})(?![A-Za-z0-9_]|…$)/g

export function splitMentions(text) {
  const source = text || ''
  const parts = []
  let last = 0
  for (const match of source.matchAll(MENTION)) {
    if (match.index > last) parts.push({ text: source.slice(last, match.index) })
    parts.push({ text: match[0], handle: match[1].toLowerCase() })
    last = match.index + match[0].length
  }
  if (last < source.length) parts.push({ text: source.slice(last) })
  return parts
}

// 소개글에서 연결할 것. 해시태그 글자는 SNS 백엔드의 tmi_sns/modules/posts/tags.py와 같다.
// 주소는 http(s)와 www만 받고, 붙여 쓴 한글과 문장 끝 부호는 주소에서 뺀다.
const URL_TEXT = /(?<![A-Za-z0-9_])(?:https?:\/\/|www\.)[A-Za-z0-9\-._~:/?#@!$&'*+,;=%]*[A-Za-z0-9/_=&#%-]/
const HASHTAG = /#[\p{L}\p{N}_]+/
const LINK = new RegExp(`(?<url>${URL_TEXT.source})|${MENTION.source}|(?<tag>${HASHTAG.source})`, 'gu')

export function splitLinks(text) {
  const source = text || ''
  const parts = []
  let last = 0
  for (const match of source.matchAll(LINK)) {
    if (match.index > last) parts.push({ text: source.slice(last, match.index) })
    const { url, tag } = match.groups
    if (url) parts.push({ text: url, href: url.startsWith('www.') ? 'https://' + url : url, external: true })
    else if (tag) parts.push({ text: tag, href: '#/search/' + encodeURIComponent(tag) })
    else parts.push({ text: match[0], href: '#/profile/' + match[0].slice(1).toLowerCase() })
    last = match.index + match[0].length
  }
  if (last < source.length) parts.push({ text: source.slice(last) })
  return parts
}

// 글에 #으로 적은 태그의 이름. 서버가 저장하는 이름처럼 소문자로 맞춘다.
const tagName = text => text.slice(1).normalize('NFKC').toLowerCase()
export function inlineTags(text) {
  return ((text || '').match(new RegExp(HASHTAG.source, 'gu')) || []).map(tagName)
}

// 본문에서 그 글의 태그로 저장된 #낱말만 검색으로 잇는다.
export function splitTags(text, tags) {
  const parts = []
  let last = 0
  for (const match of text.matchAll(new RegExp(HASHTAG.source, 'gu'))) {
    if (!tags.includes(tagName(match[0]))) continue
    if (match.index > last) parts.push({ text: text.slice(last, match.index) })
    parts.push({ text: match[0], tag: tagName(match[0]) })
    last = match.index + match[0].length
  }
  if (last < text.length) parts.push({ text: text.slice(last) })
  return parts
}

// 커서 바로 앞에서 입력 중인 @검색어. 닉네임으로도 찾으므로 한글도 받는다.
export function activeMention(text, caret) {
  const match = text.slice(0, caret).match(/(?<![A-Za-z0-9_.+\-/@])@([\p{L}\p{N}_]{1,20})$/u)
  return match && { start: match.index, query: match[1] }
}

export function insertMention(text, caret, start, handle) {
  const rest = text.slice(caret).replace(/^[A-Za-z0-9_]+/, '')
  const inserted = text.slice(0, start) + '@' + handle
  return { text: inserted + (/^\s/.test(rest) ? '' : ' ') + rest, caret: inserted.length + 1 }
}

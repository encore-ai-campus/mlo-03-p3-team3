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

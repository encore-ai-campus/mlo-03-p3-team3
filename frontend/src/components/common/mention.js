// 본문의 @아이디. 가입 규칙(영문 소문자·숫자·_ 3–20자)에 맞는 것만 찾고 이메일 속 @는 건너뛴다.
const MENTION = /(?<![A-Za-z0-9_.@])@([a-z0-9_]{3,20})(?![A-Za-z0-9_])/g

// 글자와 @아이디를 나눈다. 화면은 이 조각으로 링크를 만들어 v-html을 쓰지 않는다.
export function splitMentions(text) {
  const parts = []
  let last = 0
  for (const match of (text || '').matchAll(MENTION)) {
    if (match.index > last) parts.push({ text: text.slice(last, match.index) })
    parts.push({ text: match[0], handle: match[1] })
    last = match.index + match[0].length
  }
  if (last < (text || '').length) parts.push({ text: text.slice(last) })
  return parts
}

// 답글 달기로 자동으로 넣은 맨 앞의 @아이디만 뺀다. 직접 쓴 내용은 그대로 둔다.
export function dropMention(text, handle) {
  const tag = '@' + handle
  if (!handle || !text.startsWith(tag) || /[A-Za-z0-9_]/.test(text[tag.length] || '')) return text
  return text.slice(tag.length).replace(/^ /, '')
}

export function swapMention(text, from, to) {
  return `@${to} ${dropMention(text, from)}`
}

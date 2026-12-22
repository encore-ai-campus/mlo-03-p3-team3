// 답글 달기로 입력창 맨 앞에 자동으로 넣는 @아이디. 직접 쓴 내용은 그대로 둔다.
export function dropReplyTag(text, handle) {
  const tag = '@' + handle
  if (!handle || !text.startsWith(tag) || /[A-Za-z0-9_]/.test(text[tag.length] || '')) return text
  return text.slice(tag.length).replace(/^ /, '')
}

export function swapReplyTag(text, from, to) {
  return `@${to} ${dropReplyTag(text, from)}`
}

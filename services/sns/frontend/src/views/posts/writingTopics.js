import { writingTopics } from '../../api/topics'
import { inlineTags } from '../../components/common/mention'

export function composeTags(labels, content, saved = []) {
  // 입력을 바꾸지 않았다면 '겨울 캠핑'처럼 공백을 포함한 태그의 경계를 보존한다.
  const entered = labels === saved.join(' ') ? saved : labels.split(/[\s,#]+/)
  const inline = (content.match(/#[\p{L}\p{N}_]+/gu) || []).map(tag => tag.slice(1))
  return [...new Set([...entered, ...inline].filter(Boolean).map(tag => tag.toLowerCase()))]
}

// 수정할 때 태그 칸에 채울 태그. 본문에 #으로 적은 것은 본문에서 다시 읽으므로 뺀다.
// 그대로 두면 본문에서 지운 태그가 태그 칸에 남아 개수에 계속 들어간다.
export function typedOnly(saved, content) {
  const written = inlineTags(content)
  return saved.filter(tag => !written.includes(tag.normalize('NFKC').toLowerCase()))
}

export function withTopic(tags, topic) {
  if (!topic) return tags
  const name = topic.label.normalize('NFKC').trim().replace(/^#+/, '').trim().toLowerCase()
  if (!name || tags.some(t => t.normalize('NFKC').toLowerCase() === name)) return tags
  return [...tags, name]
}

export async function stillApproved(topic) {
  try {
    const data = await writingTopics(AbortSignal.timeout(2000))
    return data.items.some(item => item.id === topic.id && item.label === topic.label)
  } catch {
    return false
  }
}

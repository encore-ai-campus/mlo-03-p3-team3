import { writingTopics } from '../../api/topics'

export function composeTags(labels, content, saved = []) {
  // 입력을 바꾸지 않았다면 '겨울 캠핑'처럼 공백을 포함한 태그의 경계를 보존한다.
  const entered = labels === saved.join(' ') ? saved : labels.split(/[\s,#]+/)
  const inline = (content.match(/#[\p{L}\p{N}_]+/gu) || []).map(tag => tag.slice(1))
  return [...new Set([...entered, ...inline].filter(Boolean).map(tag => tag.toLowerCase()))]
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

import { writingTopics } from '../../api/topics'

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

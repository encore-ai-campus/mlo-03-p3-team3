import { api } from './session'

export const writingTopics = signal => api('trends/topics?period=day', { signal })

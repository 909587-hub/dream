import { apiSend } from './client'

export interface SuggestedTopic {
  title: string
  angle: string
  reason: string
  keywords: string[]
  sourceIndexes: number[]
}

export interface TopicSource {
  title: string
  url: string
  snippet: string
  site: string
  date?: string
  category: string
  index: number
}

export interface TopicSuggestResult {
  industry: string
  topics: SuggestedTopic[]
  sources: TopicSource[]
  degraded: boolean
  note: string
  generatedAt: string
}

export function suggestTopics(industry: string): Promise<TopicSuggestResult> {
  return apiSend<TopicSuggestResult>('/topics/suggest', 'POST', { industry })
}

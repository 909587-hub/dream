import { apiGet, apiSend } from './client'

export type TopicType = 'hot' | 'evergreen' | 'highfreq'

export interface TopicScores {
  heat: number
  relevance: number
  angleValue: number
  styleBonus: number
  total: number
}

export interface TopicScoreReasons {
  heat: string
  relevance: string
  angleValue: string
}

export interface SuggestedTopic {
  id?: string
  type?: TopicType | string
  title: string
  titleCandidates?: string[]
  angle: string
  angles?: string[]
  reason: string
  keywords: string[]
  sourceIndexes: number[]
  hotIndexes?: number[]
  scores?: TopicScores
  scoreReasons?: Partial<TopicScoreReasons>
  clickPotential?: string
  framework?: string
  workload?: string
  outlinePreview?: string[]
  historyNote?: string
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

export interface HotClusterMember {
  title: string
  source: string
  rank: number
  hot?: number | null
  url: string
}

export interface HotCluster {
  title: string
  members: HotClusterMember[]
  sourceCount: number
  bestRank: number
  heat: number
  url: string
}

export interface TopicProfile {
  directions: string[]
  target_reader: string
  content_style: string
  blacklist: string[]
  evergreen_topics: string[]
  default_include_hot: boolean
  max_topics: number
}

export interface TopicProfileApplied {
  directions: string[]
  target_reader: string
  content_style: string
}

export interface TopicSuggestStats {
  candidates: number
  kept: number
  filteredBlacklist: number
  filteredDuplicate: number
  hotClusters: number
  failedHotSources?: string[]
  short?: number
}

export interface TopicSuggestResult {
  industry: string
  topics: SuggestedTopic[]
  sources: TopicSource[]
  hotClusters?: HotCluster[]
  profileApplied?: TopicProfileApplied
  stats?: TopicSuggestStats
  degraded: boolean
  note: string
  generatedAt: string
}

export interface SuggestTopicsOptions {
  includeHot?: boolean
  limit?: number
}

export function suggestTopics(
  industry: string,
  options: SuggestTopicsOptions = {},
): Promise<TopicSuggestResult> {
  const body: Record<string, unknown> = { industry }
  if (options.includeHot !== undefined) body.includeHot = options.includeHot
  if (options.limit !== undefined) body.limit = options.limit
  return apiSend<TopicSuggestResult>('/topics/suggest', 'POST', body)
}

export function getTopicProfile(): Promise<{ profile: TopicProfile }> {
  return apiGet<{ profile: TopicProfile }>('/topics/profile')
}

export function saveTopicProfile(profile: TopicProfile): Promise<{ profile: TopicProfile }> {
  return apiSend<{ profile: TopicProfile }>('/topics/profile', 'PUT', profile)
}

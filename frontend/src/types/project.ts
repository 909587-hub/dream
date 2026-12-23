export interface SourceHit {
  title: string
  url: string
  snippet: string
  site: string
  date?: string
  angle?: string
  index?: number
  placeholder?: boolean
}

export interface DigestFact {
  point: string
  sourceIndex?: number | null
}

export interface DigestQuote {
  text: string
  speaker?: string
  sourceIndex?: number | null
}

export interface ResearchDigest {
  summary: string
  angles: string[]
  facts: DigestFact[]
  quotes: DigestQuote[]
  gaps: string[]
}

export interface Research {
  brief?: Record<string, string>
  topic: string
  angles: string[]
  sources: SourceHit[]
  digest: ResearchDigest | null
  degraded: boolean
  note: string
}

export interface OutlineSection {
  id: string
  heading: string
  summary: string
  points: string[]
  sourceIndexes: number[]
  imageHint: string
  wordBudget: number
}

export interface Outline {
  title: string
  subtitle: string
  angle: string
  audience: string
  tone: string
  targetWords: number
  sections: OutlineSection[]
}

export interface ArticleSection {
  id: string
  heading: string
  markdown: string
  words: number
  imageHint?: string
  sourceIndexes?: number[]
}

export interface Article {
  editorial?: {
    score: number | null
    passed: boolean
    critical: boolean
    issues: string[]
    rounds: number
    target: number
  }
  intro?: string
  title: string
  subtitle?: string
  sections: ArticleSection[]
  markdown: string
  words: number
}

export interface IllustrationCredit {
  text: string
  url: string
}

export interface IllustrationCandidate {
  id: string
  kind: 'original' | 'generated' | 'uploaded'
  imageUrl: string
  remoteUrl?: string
  pageUrl?: string
  pageTitle?: string
  caption?: string
  siteName?: string
  width?: number
  height?: number
  bytes?: number
  score?: number
  credit?: IllustrationCredit
  visionFit?: number | null
  visionReason?: string
}

export interface IllustrationSection {
  locked?: boolean
  sectionId: string
  heading: string
  query: string
  chosenId: string | null
  candidates: IllustrationCandidate[]
  error?: string
}

export interface Illustrations {
  sections: IllustrationSection[]
  degraded: boolean
  note: string
}

export interface LayoutResult {
  options?: {
    insertAt: string
    showCredits: boolean
    showSources: boolean
    showContents?: boolean
    showFollow: boolean
  }
  theme: string
  markdown: string
  html: string
  imageCount: number
  words: number
}

export interface CoverBrief {
  concept: string
  subject: string
  scene: string
  palette: string
  mood: string
  negative: string
  error?: string
}

export interface CoverVariant {
  id: string
  imageUrl?: string
  remoteUrl?: string
  size?: string
  model?: string
  error?: string
}

export interface Cover {
  brief: CoverBrief
  prompt: string
  style: string
  size: string
  materials: string[]
  variants: CoverVariant[]
  chosenId: string | null
  error: string
}

export interface Author {
  name: string
  background: string
  style: string
  audience: string
  habits: string
  avoid: string
  prompt: string
}

export interface Requirements {
  brief?: Record<string, string>
  author?: Author | null
  words: number
  style: string
  extra: string
  topicMeta?: {
    keywords?: string[]
    type?: string
    framework?: string
    score?: number
  }
}

export interface ReviewRuleItem {
  key: string
  label: string
  level: 'ok' | 'warn'
  count: number
  examples: string[]
  detail: string
}

export interface ReviewRules {
  words: number
  paragraphs: number
  warns: number
  items: ReviewRuleItem[]
}

export interface ReviewDimension {
  key: string
  label: string
  score: number
  reason: string
}

export interface ReviewIssue {
  quote: string
  problem: string
  suggestion: string
}

export interface ReviewJudge {
  overall: number
  dimensions: ReviewDimension[]
  strengths: string[]
  issues: ReviewIssue[]
  summary: string
}

export interface ReviewModel {
  role: string
  provider: string
  model: string
}

export interface Review {
  generatedAt: string
  words: number
  model: ReviewModel | null
  rules: ReviewRules
  judge: ReviewJudge | null
  judgeError: string
  note: string
}

export interface Project {
  id: string
  topic: string
  notes: string
  requirements: Requirements
  createdAt: string
  updatedAt: string
  step: number
  research: Research | null
  outline: Outline | null
  article: Article | null
  review: Review | null
  illustrations: Illustrations | null
  layout: LayoutResult | null
  cover: Cover | null
}

export interface ProjectSummary {
  topicConfirmed?: boolean
  id: string
  topic: string
  title: string
  step: number
  words: number
  hasCover: boolean
  updatedAt: string
}

export type StepKey = 'topic' | 'research' | 'outline' | 'content' | 'illustrate' | 'layout' | 'cover'

/** 可以发起任务步骤：六步流水线 + 正文评审（不占步骤条位置） */
export type JobStep = Exclude<StepKey, 'topic'> | 'review'

export interface JobEventProgress {
  stage?: string
  message?: string
  index?: number
  total?: number
  [key: string]: unknown
}

export interface JobInfo {
  id: string
  projectId: string
  step: string
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'canceled'
  params: Record<string, unknown>
  result: Record<string, unknown> | null
  error: string | null
  attempts: number
  maxAttempts: number
}

export interface StepJobResponse {
  job_id: string
  job: JobInfo
}

/* ---------- Skill 清单与提交预览 ---------- */

export interface SkillOutputField {
  key: string
  label?: string
  type?: string
  description?: string
}

export interface SkillModelRef {
  role: string
  purpose: string
}

export interface SkillManifest {
  key: string
  name: string
  version: string
  description: string
  step: string
  runnable: boolean
  requires: string[]
  models: SkillModelRef[]
  outputs: SkillOutputField[]
}

export interface SkillInput {
  key: string
  label: string
  source: string
  required: boolean
  present: boolean
  value: unknown
  summary: string
  note: string
}

export interface SkillSearchChainItem {
  key: string
  label: string
}

export interface SkillCall {
  key: string
  label: string
  kind: 'llm' | 'vision' | 'image' | 'search'
  role?: string
  roleLabel?: string
  provider?: string
  model?: string
  api?: string
  temperature?: number | null
  maxOutputTokens?: number | null
  size?: string | null
  ready?: boolean
  reason?: string
  system?: string
  prompt?: string
  outputFormat?: string
  outputFields?: SkillOutputField[]
  note?: string
  chain?: SkillSearchChainItem[]
  query?: string
  limit?: number
  intent?: string
}

export interface SkillPreview {
  skill: Pick<SkillManifest, 'key' | 'name' | 'version' | 'description' | 'step' | 'runnable'>
  ready: boolean
  inputs: SkillInput[]
  calls: SkillCall[]
  outputs: SkillOutputField[]
  warnings: string[]
  params: Record<string, unknown>
  notes: string[]
}

export interface SkillRun {
  id: number
  jobId: string
  projectId: string
  skill: string
  skillVersion: string
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'canceled'
  params: Record<string, unknown>
  snapshot: SkillPreview
  artifactVersion: number | null
  error: string | null
  createdAt: string | null
  startedAt: string | null
  finishedAt: string | null
}

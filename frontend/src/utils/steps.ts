import type { Project, StepKey } from '../types/project'

export interface StepDef {
  key: StepKey
  name: string
  need: 'topic' | 'research' | 'outline' | 'article' | null
}

export const STEPS: StepDef[] = [
  { key: 'topic', name: '选题', need: null },
  { key: 'research', name: '资料搜集', need: 'topic' },
  { key: 'outline', name: '大纲', need: 'research' },
  { key: 'content', name: '正文', need: 'outline' },
  { key: 'illustrate', name: '配图', need: 'article' },
  { key: 'layout', name: '排版', need: 'article' },
  { key: 'cover', name: '封面', need: 'article' },
]

/** 与 STEPS 一一对应的产物字段，用来判断该步是否已完成 */
export const STEP_FIELDS = [
  'topic',
  'research',
  'outline',
  'article',
  'illustrations',
  'layout',
  'cover',
] as const

export function isStepKey(value: unknown): value is StepKey {
  return typeof value === 'string' && STEPS.some((s) => s.key === value)
}

export function stepDone(project: Project | null, index: number): boolean {
  if (!project) return false
  if (index === 0) return Boolean(project.requirements.brief?.theme || project.research)
  return Boolean(project[STEP_FIELDS[index] ?? 'research'])
}

export function stepUnlocked(project: Project | null, index: number): boolean {
  const need = STEPS[index]?.need
  if (!need) return true
  if (need === 'topic') return stepDone(project, 0)
  return Boolean(project?.[need])
}

export function firstUnfinishedIndex(project: Project | null): number {
  const i = STEP_FIELDS.findIndex((_, index) => !stepDone(project, index))
  return i < 0 ? STEPS.length - 1 : i
}

export function stepIndexByKey(key: StepKey): number {
  return STEPS.findIndex((s) => s.key === key)
}

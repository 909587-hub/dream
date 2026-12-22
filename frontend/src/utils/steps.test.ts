import { describe, expect, it } from 'vitest'
import type { Project } from '../types/project'
import {
  STEPS,
  firstUnfinishedIndex,
  isStepKey,
  stepDone,
  stepIndexByKey,
  stepUnlocked,
} from './steps'

function makeProject(overrides: Partial<Project> = {}): Project {
  return {
    id: 'p1',
    topic: '选题',
    notes: '',
    requirements: { words: 2000, style: '专业', extra: '' },
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    step: 0,
    research: null,
    outline: null,
    article: null,
    review: null,
    illustrations: null,
    layout: null,
    cover: null,
    ...overrides,
  }
}

describe('steps', () => {
  it('lists seven steps in pipeline order', () => {
    expect(STEPS.map((s) => s.key)).toEqual([
      'topic',
      'research',
      'outline',
      'content',
      'illustrate',
      'layout',
      'cover',
    ])
  })

  it('recognises step keys only', () => {
    expect(isStepKey('content')).toBe(true)
    expect(isStepKey('research')).toBe(true)
    expect(isStepKey('nope')).toBe(false)
    expect(isStepKey(undefined)).toBe(false)
    expect(isStepKey(['outline'])).toBe(false)
    expect(stepIndexByKey('layout')).toBe(5)
  })

  it('reports done state from artifact presence', () => {
    const p = makeProject({ research: {} as Project['research'] })
    expect(stepDone(p, 0)).toBe(true)
    expect(stepDone(p, 1)).toBe(true)
    expect(stepDone(p, 2)).toBe(false)
    expect(stepDone(null, 0)).toBe(false)
  })

  it('unlocks steps according to prerequisites', () => {
    const p = makeProject()
    expect(stepUnlocked(p, 0)).toBe(true)
    expect(stepUnlocked(p, 1)).toBe(false)
    p.requirements.brief = { theme: '行业分析' }
    expect(stepUnlocked(p, 1)).toBe(true)
    expect(firstUnfinishedIndex(p)).toBe(1)
    expect(stepUnlocked(p, 2)).toBe(false)
    expect(stepUnlocked(p, 3)).toBe(false)
    expect(stepUnlocked(p, 4)).toBe(false)
    expect(stepUnlocked(p, 5)).toBe(false)
    expect(stepUnlocked(p, 6)).toBe(false)
    expect(stepUnlocked(null, 0)).toBe(true)
    expect(stepUnlocked(null, 1)).toBe(false)

    const withArticle = makeProject({
      research: {} as Project['research'],
      outline: {} as Project['outline'],
      article: {} as Project['article'],
    })
    expect(stepUnlocked(withArticle, 3)).toBe(true)
    expect(stepUnlocked(withArticle, 4)).toBe(true)
    expect(stepUnlocked(withArticle, 5)).toBe(true)
  })

  it('finds the first unfinished step, falling back to the last one', () => {
    expect(firstUnfinishedIndex(makeProject())).toBe(0)
    expect(firstUnfinishedIndex(makeProject({ research: {} as Project['research'] }))).toBe(2)
    expect(
      firstUnfinishedIndex(
        makeProject({
          research: {} as Project['research'],
          outline: {} as Project['outline'],
          article: {} as Project['article'],
          illustrations: {} as Project['illustrations'],
          layout: {} as Project['layout'],
        }),
      ),
    ).toBe(6)
    expect(
      firstUnfinishedIndex(
        makeProject({
          research: {} as Project['research'],
          outline: {} as Project['outline'],
          article: {} as Project['article'],
          illustrations: {} as Project['illustrations'],
          layout: {} as Project['layout'],
          cover: {} as Project['cover'],
        }),
      ),
    ).toBe(6)
  })
})

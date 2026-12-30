// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useProjectsStore } from '../stores/projects'
import type { Project } from '../types/project'
import StepOutline from './StepOutline.vue'

function makeProject(): Project {
  return {
    id: 'p1',
    topic: '选题',
    notes: '',
    requirements: { words: 2000, extra: '' },
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    step: 2,
    research: null,
    outline: {
      title: '主标题',
      titleCandidates: ['候选标题一', '候选标题二'],
      subtitle: '导语',
      endingQuestion: '',
      angle: '主线',
      audience: '读者',
      targetWords: 2000,
      sections: [
        {
          id: 's1',
          heading: '第一节',
          summary: '',
          points: [],
          sourceIndexes: [],
          imageHint: '',
          wordBudget: 2000,
        },
      ],
    },
    article: null,
    illustrations: null,
    layout: null,
    cover: null,
  }
}

async function setup(project: Project) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const projects = useProjectsStore()
  projects.current = project
  const w = mount(StepOutline, { props: { project }, global: { plugins: [pinia] } })
  return { w, projects }
}

describe('StepOutline', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('shows the suggested target words and adopts it on click', async () => {
    const project = makeProject()
    project.outline!.suggestedWords = 2800
    const { w } = await setup(project)

    const hint = w.get('[data-testid="outline-words-suggestion"]')
    expect(hint.text()).toContain('2800')
    const wordsInput = () => w.get('[data-testid="outline-target-words"]').element as HTMLInputElement
    expect(wordsInput().value).toBe('2000')

    await hint.get('button').trigger('click')
    expect(wordsInput().value).toBe('2800')
    expect(w.find('[data-testid="outline-words-suggestion"] button').exists()).toBe(false)
  })

  it('hides the suggestion when it matches the current target words', async () => {
    const project = makeProject()
    project.outline!.suggestedWords = 2000
    const { w } = await setup(project)

    expect(w.get('[data-testid="outline-words-suggestion"]').text()).toContain('2000')
    expect(w.find('[data-testid="outline-words-suggestion"] button').exists()).toBe(false)
  })

  it('fills the title from a candidate and saves the ending question', async () => {
    const project = makeProject()
    const { w, projects } = await setup(project)
    const saveSpy = vi.spyOn(projects, 'saveOutline').mockImplementation(async (outline) => {
      projects.current = { ...project, outline }
      return projects.current
    })

    const candidates = w.findAll('[data-testid="title-candidate"]')
    expect(candidates).toHaveLength(2)
    expect(candidates[0]?.text()).toBe('候选标题一')
    await candidates[1]!.trigger('click')
    expect((w.get('[data-testid="outline-title"]').element as HTMLInputElement).value).toBe(
      '候选标题二',
    )

    await w.get('[data-testid="outline-ending-question"]').setValue('你会怎么选？')
    await w.get('[data-testid="save-outline"]').trigger('click')
    await flushPromises()

    expect(saveSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        title: '候选标题二',
        endingQuestion: '你会怎么选？',
        titleCandidates: ['候选标题一', '候选标题二'],
      }),
    )
  })
})

describe('StepOutline article type', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('shows article type selector and saves the chosen type with outline', async () => {
    const project = makeProject()
    project.outline!.articleType = 'hotspot'
    const { w, projects } = await setup(project)
    const select = w.get('[data-testid="outline-article-type"]').element as HTMLSelectElement
    expect(select.value).toBe('hotspot')

    const options = Array.from(select.options).map((o) => o.value)
    expect(options).toEqual(
      expect.arrayContaining(['auto', 'hotspot', 'investigative', 'announcement', 'explainer', 'opinion']),
    )

    const saveSpy = vi.spyOn(projects, 'saveOutline').mockImplementation(async (outline) => {
      projects.current = { ...project, outline }
      return projects.current
    })
    await w.get('[data-testid="outline-article-type"]').setValue('investigative')
    await w.get('[data-testid="save-outline"]').trigger('click')
    await flushPromises()

    expect(saveSpy).toHaveBeenCalledWith(
      expect.objectContaining({ articleType: 'investigative' }),
    )
  })
})

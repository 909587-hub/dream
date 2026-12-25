// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useJobStore } from '../stores/job'
import { useProjectsStore } from '../stores/projects'
import type { Project } from '../types/project'
import StepContent from './StepContent.vue'

function makeProject(overrides: Partial<Project> = {}): Project {
  return {
    id: 'p1',
    topic: '选题',
    notes: '',
    requirements: { words: 2000, extra: '' },
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    step: 2,
    research: null,
    outline: null,
    article: {
      title: '标题',
      sections: [
        { id: 's1', heading: '第一节', markdown: '## 第一节\n\n正文内容。', words: 8 },
      ],
      markdown: '## 第一节\n\n正文内容。',
      words: 8,
    },
    illustrations: null,
    layout: null,
    cover: null,
    ...overrides,
  }
}

async function setup(project: Project) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const projects = useProjectsStore()
  projects.current = project
  vi.spyOn(projects, 'refresh').mockResolvedValue()
  const job = useJobStore()
  const runSpy = vi.spyOn(job, 'run').mockResolvedValue()
  const w = mount(StepContent, { props: { project }, global: { plugins: [pinia] } })
  return { w, job, runSpy }
}

describe('StepContent', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('runs content without an existing article', async () => {
    const { w, runSpy } = await setup(makeProject({ article: null }))
    await w.get('[data-testid="run-content"]').trigger('click')
    expect(runSpy).toHaveBeenCalledWith(
      'p1',
      'content',
      expect.objectContaining({ author: expect.objectContaining({ name: '公众号主笔' }) }),
    )
  })

  it('edits article sections and saves them', async () => {
    const project = makeProject()
    const { w } = await setup(project)
    const projects = useProjectsStore()
    const saveSpy = vi.spyOn(projects, 'saveArticle').mockImplementation(async (sections) => {
      projects.current = {
        ...project,
        article: {
          ...project.article!,
          sections: sections.map((s) => ({
            id: s.id,
            heading: '新标题',
            markdown: s.markdown,
            words: 10,
          })),
          markdown: sections.map((s) => s.markdown).join('\n\n'),
          words: 10,
        },
      }
      return projects.current
    })

    expect(w.find('[data-testid="article-editor"]').exists()).toBe(false)
    await w.get('[data-testid="edit-article"]').trigger('click')
    expect(w.find('[data-testid="article-editor"]').exists()).toBe(true)
    expect(w.find('[data-testid="article-section"]').exists()).toBe(false)
    const ta = w.get('[data-testid="article-textarea"]')
    expect((ta.element as HTMLTextAreaElement).value).toContain('正文内容。')
    await w.get('#article-intro').setValue('新的开场。')
    await ta.setValue('## 新标题\n\n改过的内容。')
    await w.get('[data-testid="save-article"]').trigger('click')
    await flushPromises()
    expect(saveSpy).toHaveBeenCalledWith([{ id: 's1', markdown: '## 新标题\n\n改过的内容。' }], '新的开场。')
    expect(w.find('[data-testid="article-editor"]').exists()).toBe(false)
    expect(w.find('[data-testid="article-section"]').exists()).toBe(true)
  })

  it('cancels editing without saving and warns about downstream invalidation', async () => {
    const project = makeProject({
      illustrations: { sections: [], degraded: false, note: '' },
    })
    const { w } = await setup(project)
    await w.get('[data-testid="edit-article"]').trigger('click')
    expect(w.find('[data-testid="article-edit-warn"]').exists()).toBe(true)
    await w.get('[data-testid="article-textarea"]').setValue('改了一点')
    await w.get('[data-testid="cancel-article"]').trigger('click')
    expect(w.find('[data-testid="article-editor"]').exists()).toBe(false)
    // 再次进入编辑，草稿应回到已保存的内容
    await w.get('[data-testid="edit-article"]').trigger('click')
    expect(
      (w.get('[data-testid="article-textarea"]').element as HTMLTextAreaElement).value,
    ).toContain('正文内容。')
  })

  it('refuses to save an empty section', async () => {
    const { w } = await setup(makeProject())
    const projects = useProjectsStore()
    const saveSpy = vi.spyOn(projects, 'saveArticle')
    await w.get('[data-testid="edit-article"]').trigger('click')
    await w.get('[data-testid="article-textarea"]').setValue('   ')
    await w.get('[data-testid="save-article"]').trigger('click')
    await flushPromises()
    expect(saveSpy).not.toHaveBeenCalled()
    expect(w.find('[data-testid="article-editor"]').exists()).toBe(true)
  })
})

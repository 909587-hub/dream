// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useJobStore } from '../stores/job'
import { useProjectsStore } from '../stores/projects'
import type { Project, Review } from '../types/project'
import StepContent from './StepContent.vue'

function makeProject(overrides: Partial<Project> = {}): Project {
  return {
    id: 'p1',
    topic: '选题',
    notes: '',
    requirements: { words: 2000, style: '专业', extra: '' },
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
    review: null,
    illustrations: null,
    layout: null,
    cover: null,
    ...overrides,
  }
}

function makeReview(overrides: Partial<Review> = {}): Review {
  return {
    generatedAt: '2026-12-21T00:00:00.000Z',
    words: 8,
    model: { role: 'reviewer', provider: 'ark', model: 'm-reviewer' },
    rules: {
      words: 8,
      paragraphs: 1,
      warns: 1,
      items: [
        {
          key: 'cliche',
          label: '套话/模板腔',
          level: 'warn',
          count: 2,
          examples: ['综上所述'],
          detail: '发现 2 处常见套话',
        },
        {
          key: 'dashes',
          label: '破折号密度',
          level: 'ok',
          count: 0,
          examples: [],
          detail: '全文 0 处',
        },
      ],
    },
    judge: {
      overall: 4,
      dimensions: [
        { key: 'naturalness', label: '自然度/人味', score: 4, reason: '读起来自然' },
        { key: 'substance', label: '信息量与具体性', score: 3, reason: '例子略少' },
      ],
      strengths: ['切题'],
      issues: [{ quote: '综上所述', problem: '套话', suggestion: '直接给结论' }],
      summary: '整体不错',
    },
    judgeError: '',
    note: '仅供参考',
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

  it('hides the review card until an article exists', async () => {
    const { w, runSpy } = await setup(makeProject({ article: null }))
    expect(w.find('[data-testid="review-card"]').exists()).toBe(false)
    await w.get('[data-testid="run-content"]').trigger('click')
    expect(runSpy).toHaveBeenCalledWith('p1', 'content', {})
  })

  it('shows the review button and runs the review job step', async () => {
    const { w, runSpy } = await setup(makeProject())
    expect(w.get('[data-testid="run-review"]').text()).toBe('评审打分（参考）')
    await w.get('[data-testid="run-review"]').trigger('click')
    await flushPromises()
    expect(runSpy).toHaveBeenCalledWith('p1', 'review', {})
  })

  it('renders judge score, dimensions, strengths, issues and rule checks', async () => {
    const { w } = await setup(makeProject({ review: makeReview() }))
    expect(w.get('[data-testid="run-review"]').text()).toBe('重新评审')
    expect(w.get('[data-testid="review-score"]').text()).toBe('4')
    expect(w.get('[data-testid="review-model"]').text()).toBe('ark / m-reviewer')
    expect(w.get('[data-testid="review-summary"]').text()).toBe('整体不错')
    expect(w.findAll('[data-testid="review-dimension"]')).toHaveLength(2)
    expect(w.get('[data-testid="review-dimensions"]').text()).toContain('自然度/人味')
    expect(w.get('[data-testid="review-strengths"]').text()).toContain('切题')
    const issues = w.get('[data-testid="review-issues"]').text()
    expect(issues).toContain('「综上所述」')
    expect(issues).toContain('建议：直接给结论')
    expect(w.get('[data-testid="review-rules-title"]').text()).toContain('规则检查（1 项提醒）')
    expect(w.findAll('[data-testid="review-rules"] .rv-rule')).toHaveLength(2)
    const cliche = w.get('[data-testid="review-rule-cliche"]')
    expect(cliche.classes()).toContain('warn')
    expect(cliche.text()).toContain('套话/模板腔（2）')
    expect(cliche.text()).toContain('综上所述')
    expect(w.get('[data-testid="review-rule-dashes"]').classes()).toContain('ok')
    expect(w.get('[data-testid="review-note"]').text()).toBe('仅供参考')
  })

  it('shows judgeError while still showing rule results', async () => {
    const { w } = await setup(
      makeProject({
        review: makeReview({
          judge: null,
          model: null,
          judgeError: '未配置 reviewer 角色（config/models.json）',
        }),
      }),
    )
    expect(w.find('[data-testid="review-score"]').exists()).toBe(false)
    expect(w.get('[data-testid="review-judge-error"]').text()).toContain('未配置 reviewer 角色')
    expect(w.find('[data-testid="review-rules"]').exists()).toBe(true)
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

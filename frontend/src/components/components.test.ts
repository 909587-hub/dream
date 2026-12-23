// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Project } from '../types/project'
import DegradedNote from './DegradedNote.vue'
import OutlineSectionEditor from './OutlineSectionEditor.vue'
import StepTabs from './StepTabs.vue'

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

describe('StepTabs', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('emits select for unlocked steps and ignores locked ones', async () => {
    const w = mount(StepTabs, {
      props: { project: makeProject({ research: {} as Project['research'] }), current: 0 },
    })
    await w.get('[data-testid="step-tab-outline"]').trigger('click')
    expect(w.emitted('select')).toEqual([[2]])

    await w.get('[data-testid="step-tab-content"]').trigger('click')
    expect(w.emitted('select')).toHaveLength(1)
    expect(w.get('[data-testid="step-tab-content"]').classes()).toContain('lock')
    expect(w.get('[data-testid="step-tab-research"]').classes()).toContain('done')
    expect(w.get('[data-testid="step-tab-topic"]').classes()).toContain('on')
  })
})

describe('OutlineSectionEditor', () => {
  function makeSection() {
    return {
      id: 's1',
      heading: '第一节',
      summary: '要点概述',
      points: ['甲', '乙'],
      sourceIndexes: [0, 2],
      imageHint: '提示',
      wordBudget: 400,
    }
  }

  it('shows the fold text and toggles the editor body', async () => {
    const w = mount(OutlineSectionEditor, {
      props: { section: makeSection(), index: 0, total: 2 },
    })
    expect(w.text()).toContain('要点概述')
    expect(w.classes()).not.toContain('open')
    await w.get('.ops .iconbtn').trigger('click')
    expect(w.classes()).toContain('open')
    expect(w.find('.sec-body').exists()).toBe(true)
  })

  it('falls back to a placeholder when summary is empty', () => {
    const w = mount(OutlineSectionEditor, {
      props: { section: { ...makeSection(), summary: '' }, index: 0, total: 2 },
    })
    expect(w.get('.sec-fold').text()).toBe('（未填写本节要点）')
  })

  it('parses points per line and source indexes separated by commas or spaces', async () => {
    const section = makeSection()
    const w = mount(OutlineSectionEditor, { props: { section, index: 0, total: 2 } })
    const areas = w.findAll('.sec-body textarea')
    await areas[1]!.setValue(' 一 \n\n二\n 三 ')
    expect(section.points).toEqual(['一', '二', '三'])

    const inputs = w.findAll('.sec-body input')
    await inputs[2]!.setValue('1，3 5, x, 8')
    expect(section.sourceIndexes).toEqual([1, 3, 5, 8])
  })

  it('updates heading and emits move/remove', async () => {
    const section = makeSection()
    const w = mount(OutlineSectionEditor, { props: { section, index: 0, total: 2 } })
    await w.get('.sec-hd input').setValue('新标题')
    expect(section.heading).toBe('新标题')

    const ops = w.findAll('.ops .iconbtn')
    expect(ops[1]!.attributes('disabled')).toBeDefined() // 上移在第一项禁用
    expect(ops[2]!.attributes('disabled')).toBeUndefined()
    await ops[2]!.trigger('click')
    await ops[3]!.trigger('click')
    expect(w.emitted('move-down')).toHaveLength(1)
    expect(w.emitted('remove')).toHaveLength(1)
  })

  it('disables moving down on the last item and deleting the only item', () => {
    const w = mount(OutlineSectionEditor, {
      props: { section: makeSection(), index: 0, total: 1 },
    })
    const ops = w.findAll('.ops .iconbtn')
    expect(ops[2]!.attributes('disabled')).toBeDefined()
    expect(ops[3]!.attributes('disabled')).toBeDefined()
  })
})

describe('DegradedNote', () => {
  it('is hidden without degraded flag or note', () => {
    const w = mount(DegradedNote, { props: { degraded: false, note: '' } })
    expect(w.find('[data-testid="degraded-note"]').exists()).toBe(false)
  })

  it('linkifies urls inside the note', () => {
    const w = mount(DegradedNote, {
      props: {
        degraded: true,
        note: '当前为占位资料，前往 https://example.com/open 开通。',
      },
    })
    const a = w.get('a')
    expect(a.attributes('href')).toBe('https://example.com/open')
    expect(a.attributes('rel')).toBe('noreferrer')
    expect(w.text()).toContain('当前为占位资料')
  })

  it('uses a default message when only the flag is set', () => {
    const w = mount(DegradedNote, { props: { degraded: true } })
    expect(w.text()).toBe('当前使用占位数据')
  })
})

describe('NewTopicModal', () => {
  const push = vi.fn()
  let createProject: ReturnType<typeof vi.fn>
  let getProjects: ReturnType<typeof vi.fn>

  beforeEach(() => {
    vi.resetModules()
    push.mockReset()
  })

  async function setup(
    open = true,
    prefill?: {
      topic?: string
      notes?: string
      topicMeta?: { keywords?: string[]; type?: string; framework?: string; score?: number }
    },
  ) {
    vi.doMock('vue-router', () => ({ useRouter: () => ({ push }) }))
    createProject = vi.fn(async (payload: unknown) => ({
      project: { ...makeProject(), id: 'new-1', topic: (payload as { topic: string }).topic },
    }))
    getProjects = vi.fn(async () => ({ projects: [] }))
    vi.doMock('../api/projects', () => ({
      createProject,
      getProjects,
      getProject: vi.fn(),
      updateProject: vi.fn(),
      deleteProject: vi.fn(),
      saveOutline: vi.fn(),
      runLayout: vi.fn(),
      chooseIllustration: vi.fn(),
      chooseCover: vi.fn(),
      previewUrl: vi.fn(),
      exportMarkdownUrl: vi.fn(),
      exportHtmlUrl: vi.fn(),
    }))
    setActivePinia(createPinia())
    const { useUiStore } = await import('../stores/ui')
    const { default: Modal } = await import('./NewTopicModal.vue')
    const pinia = createPinia()
    setActivePinia(pinia)
    const ui = useUiStore()
    if (open) ui.openNewTopic(prefill)
    const w = mount(Modal, { global: { plugins: [pinia] } })
    await w.vm.$nextTick()
    return { w, ui }
  }

  it('does not render when closed', async () => {
    const { w } = await setup(false)
    expect(w.find('[data-testid="new-topic-modal"]').exists()).toBe(false)
  })

  it('requires a topic before creating', async () => {
    const { w, ui } = await setup()
    await w.get('[data-testid="create-project"]').trigger('click')
    expect(createProject).not.toHaveBeenCalled()
    expect(ui.toast?.message).toBe('请先填写选题')
    expect(ui.toast?.isErr).toBe(true)
  })

  it('prefills topic, notes and topicMeta when opened from a suggested topic', async () => {
    const notes = ['切入角度：成本结构', '选题理由：重要', '参考来源：\n- 新闻 https://a.test/1'].join(
      '\n',
    )
    const { w } = await setup(true, { topic: '推荐选题', notes })
    expect((w.get('[data-testid="topic-input"]').element as HTMLInputElement).value).toBe(
      '推荐选题',
    )
    expect((w.get('[data-testid="notes-input"]').element as HTMLTextAreaElement).value).toBe(
      notes,
    )
  })

  it('writes topicMeta into requirements and clears it for the next plain topic', async () => {
    const topicMeta = { keywords: ['算力', '推理成本'], type: 'hot', framework: '对比型', score: 8.3 }
    const { w, ui } = await setup(true, { topic: '推荐选题', notes: '', topicMeta })
    await w.get('[data-testid="create-project"]').trigger('click')
    await vi.waitFor(() => expect(push).toHaveBeenCalled())
    expect(createProject).toHaveBeenCalledWith(
      expect.objectContaining({
        requirements: expect.objectContaining({ topicMeta }),
      }),
    )

    // 普通新建不再带上上一次的 topicMeta
    createProject.mockClear()
    push.mockClear()
    ui.openNewTopic()
    await w.vm.$nextTick()
    await w.get('[data-testid="topic-input"]').setValue('普通选题')
    await w.get('[data-testid="create-project"]').trigger('click')
    await vi.waitFor(() => expect(push).toHaveBeenCalled())
    const payload = createProject.mock.calls[0]![0] as { requirements: Record<string, unknown> }
    expect(payload.requirements.topicMeta).toBeUndefined()
  })

  it('creates a project with requirements and opens the workbench', async () => {
    const { w, ui } = await setup()
    await w.get('[data-testid="topic-input"]').setValue('  新选题  ')
    await w.get('[data-testid="notes-input"]').setValue('补充说明')
    await w.get('[data-testid="words-input"]').setValue('3000')
    await w.get('[data-testid="create-project"]').trigger('click')
    await vi.waitFor(() => expect(push).toHaveBeenCalled())
    expect(createProject).toHaveBeenCalledWith({
      topic: '新选题',
      notes: '补充说明',
      requirements: {
        words: 3000, style: '有观点、好读、有节奏', extra: '',
        author: expect.objectContaining({ name: '公众号主笔' }),
      },
    })
    expect(ui.newTopicOpen).toBe(false)
    expect(push).toHaveBeenCalledWith({ name: 'workbench', params: { id: 'new-1' } })
  })
})

describe('SkillPanel', () => {
  const basePreview = {
    skill: {
      key: 'content',
      name: '生成正文',
      version: '1.1.0',
      description: '按大纲撰写正文',
      step: 'content',
      runnable: true,
    },
    ready: true,
    inputs: [
      {
        key: 'outline',
        label: '大纲',
        source: '上一步产物：大纲',
        required: true,
        present: true,
        value: { title: '算力账本' },
        summary: '算力账本 · 2 节',
        note: '包含标题与章节',
      },
    ],
    calls: [
      {
        key: 'write',
        label: '整篇撰写正文',
        kind: 'llm',
        role: 'writer',
        roleLabel: '主笔',
        provider: 'openai',
        model: 'gpt-test',
        ready: true,
        system: '系统提示词内容',
        prompt: '提交给模型的完整内容',
        outputFormat: 'JSON',
        outputFields: [{ key: 'intro', label: '前言' }],
        note: '一次生成',
      },
    ],
    outputs: [{ key: 'markdown', label: '全文 Markdown', type: 'string', description: '成稿' }],
    warnings: ['注意：这是提示'],
    params: {},
    notes: ['说明一'],
  }

  async function setup(runs: unknown[] = []) {
    vi.resetModules()
    vi.useFakeTimers()
    const previewSkill = vi.fn(async (_pid: string, skill: string) => ({
      ...basePreview,
      skill: {
        ...basePreview.skill,
        key: skill,
        name: skill === 'review' ? '正文评审（参考）' : '生成正文',
      },
    }))
    const listSkillRuns = vi.fn(async () => ({ runs }))
    vi.doMock('../api/skills', () => ({ previewSkill, getSkills: vi.fn(), listSkillRuns }))
    const pinia = createPinia()
    setActivePinia(pinia)
    const { useSkillStore } = await import('../stores/skill')
    const skill = useSkillStore()
    skill.setDraft('p1', 'content', { verify: true })
    const { default: SkillPanel } = await import('./SkillPanel.vue')
    const w = mount(SkillPanel, {
      props: { project: makeProject(), step: 'content' },
      global: { plugins: [pinia] },
    })
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    return { w, previewSkill, listSkillRuns, skill }
  }

  it('shows a compact read-only summary without any action buttons', async () => {
    const { w, previewSkill } = await setup()
    expect(previewSkill).toHaveBeenCalledWith('p1', 'content', { verify: true })
    expect(w.get('[data-testid="skill-name"]').text()).toBe('生成正文')
    expect(w.get('[data-testid="skill-ready"]').text()).toBe('就绪')
    expect(w.get('[data-testid="skill-summary"]').text()).toContain('读取 1 项输入')
    expect(w.get('[data-testid="skill-summary"]').text()).toContain('产出 1 项')
    expect(w.get('[data-testid="skill-warning-count"]').text()).toContain('1 条提醒')
    expect(w.find('[data-testid="skill-inputs"]').exists()).toBe(false)
    expect(w.findAll('button').map((b) => b.text())).not.toContain('运行')
    vi.useRealTimers()
  })

  it('shows inputs, outputs, model calls, prompts and warnings when expanded', async () => {
    const { w } = await setup()
    await w.get('[data-testid="skill-toggle"]').trigger('click')
    expect(w.get('[data-testid="skill-warnings"]').text()).toContain('注意：这是提示')
    expect(w.get('[data-testid="skill-input-outline"]').text()).toContain('大纲')
    expect(w.get('[data-testid="skill-input-outline"]').text()).toContain('算力账本 · 2 节')
    expect(w.get('[data-testid="skill-input-outline"]').text()).toContain('标题')
    const call = w.get('[data-testid="skill-call-write"]')
    expect(call.text()).toContain('openai / gpt-test')
    expect(call.text()).toContain('提交给模型的完整内容')
    expect(call.text()).toContain('系统提示词内容')
    expect(call.text()).toContain('前言')
    expect(w.get('[data-testid="skill-outputs"]').text()).toContain('全文 Markdown')
    expect(w.get('[data-testid="skill-notes"]').text()).toContain('说明一')
    vi.useRealTimers()
  })

  it('switches between content and review skills on the same step', async () => {
    const { w, previewSkill } = await setup()
    await w.get('[data-testid="skill-tab-review"]').trigger('click')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(previewSkill).toHaveBeenLastCalledWith('p1', 'review', {})
    expect(w.get('[data-testid="skill-name"]').text()).toBe('正文评审（参考）')
    vi.useRealTimers()
  })

  it('is collapsed by default and toggles the detail body', async () => {
    const { w } = await setup()
    expect(w.find('[data-testid="skill-inputs"]').exists()).toBe(false)
    await w.get('[data-testid="skill-toggle"]').trigger('click')
    expect(w.find('[data-testid="skill-inputs"]').exists()).toBe(true)
    await w.get('[data-testid="skill-toggle"]').trigger('click')
    expect(w.find('[data-testid="skill-inputs"]').exists()).toBe(false)
    vi.useRealTimers()
  })

  it('shows an empty state when the step has never run', async () => {
    const { w, listSkillRuns } = await setup()
    expect(listSkillRuns).toHaveBeenCalledWith('p1', 'content', 5)
    await w.get('[data-testid="skill-toggle"]').trigger('click')
    await w.get('[data-testid="skill-view-history"]').trigger('click')
    expect(w.get('[data-testid="skill-runs-empty"]').text()).toContain('本步还没运行过')
    vi.useRealTimers()
  })

  it('shows the last actual run snapshot with status, job, artifact version and prompts', async () => {
    const run = {
      id: 1,
      jobId: 'j1',
      projectId: 'p1',
      skill: 'content',
      skillVersion: '1.1.0',
      status: 'succeeded',
      params: {},
      snapshot: basePreview,
      artifactVersion: 2,
      error: null,
      createdAt: '2026-01-01T00:00:00Z',
      startedAt: '2026-01-01T00:00:01Z',
      finishedAt: '2026-01-01T00:00:05Z',
    }
    const { w } = await setup([run])
    expect(w.get('[data-testid="skill-last-run"]').text()).toContain('上次：成功')
    expect(w.get('[data-testid="skill-last-run"]').text()).toContain('产物 v2')
    await w.get('[data-testid="skill-toggle"]').trigger('click')
    await w.get('[data-testid="skill-view-history"]').trigger('click')
    const item = w.get('[data-testid="skill-run-j1"]')
    expect(item.text()).toContain('成功')
    expect(item.text()).toContain('Job j1')
    expect(item.text()).toContain('产物 v2')
    expect(item.get('[data-testid="skill-call-write"]').text()).toContain('提交给模型的完整内容')
    expect(item.get('[data-testid="skill-call-write"]').text()).toContain('openai / gpt-test')
    vi.useRealTimers()
  })

  it('shows failed run status and error', async () => {
    const failed = {
      id: 2,
      jobId: 'j2',
      projectId: 'p1',
      skill: 'content',
      skillVersion: '1.1.0',
      status: 'failed',
      params: {},
      snapshot: basePreview,
      artifactVersion: null,
      error: '模型调用失败',
      createdAt: '2026-01-01T00:00:00Z',
      startedAt: '2026-01-01T00:00:01Z',
      finishedAt: '2026-01-01T00:00:05Z',
    }
    const { w } = await setup([failed])
    await w.get('[data-testid="skill-toggle"]').trigger('click')
    await w.get('[data-testid="skill-view-history"]').trigger('click')
    const item = w.get('[data-testid="skill-run-j2"]')
    expect(item.text()).toContain('失败')
    expect(item.text()).toContain('模型调用失败')
    vi.useRealTimers()
  })
})

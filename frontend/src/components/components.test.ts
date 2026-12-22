// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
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

  async function setup(open = true, prefill?: { topic?: string; notes?: string }) {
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

  it('prefills topic and notes when opened from a suggested topic', async () => {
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
        words: 3000, style: '准确、克制、简洁', extra: '',
        author: expect.objectContaining({ name: '科技记者' }),
      },
    })
    expect(ui.newTopicOpen).toBe(false)
    expect(push).toHaveBeenCalledWith({ name: 'workbench', params: { id: 'new-1' } })
  })
})

// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useProjectsStore } from '../stores/projects'
import { useUiStore } from '../stores/ui'
import type { Project } from '../types/project'
import StepIllustrate from './StepIllustrate.vue'

function makeProject(): Project {
  return {
    id: 'p1',
    topic: '选题',
    notes: '',
    requirements: { words: 2000, extra: '' },
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    step: 4,
    research: null,
    outline: null,
    article: {
      title: '标题',
      sections: [{ id: 's1', heading: '第一节', markdown: '## 第一节\n\n正文', words: 8 }],
      markdown: '## 第一节\n\n正文',
      words: 8,
    },
    illustrations: {
      sections: [
        {
          sectionId: 's1',
          heading: '第一节',
          query: '',
          chosenId: null,
          candidates: [
            {
              id: 'img1',
              kind: 'original',
              imageUrl: '/assets/a.jpg',
              pageUrl: 'https://example.com/news',
              caption: '图一',
              width: 800,
              height: 600,
              visionOk: true,
            },
            {
              id: 'img2',
              kind: 'generated',
              imageUrl: '/assets/b.jpg',
              caption: '图二',
            },
          ],
        },
      ],
      degraded: false,
      note: '',
    },
    layout: null,
    cover: null,
  }
}

async function setup(project: Project) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const projects = useProjectsStore()
  projects.current = project
  const ui = useUiStore()
  const w = mount(StepIllustrate, { props: { project }, global: { plugins: [pinia] } })
  return { w, projects, ui, project }
}

describe('StepIllustrate', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('opens the lightbox when clicking a candidate image without changing the choice', async () => {
    const { w, projects, ui, project } = await setup(makeProject())
    const chooseSpy = vi.spyOn(projects, 'chooseImage').mockResolvedValue(project)

    await w.get('[data-testid="cand-s1-0"] img').trigger('click')

    expect(ui.lightboxSrc).toBe('/assets/a.jpg')
    expect(chooseSpy).not.toHaveBeenCalled()
  })

  it('still selects a candidate when clicking its caption and always offers 放大', async () => {
    const { w, projects, project } = await setup(makeProject())
    const chooseSpy = vi.spyOn(projects, 'chooseImage').mockResolvedValue(project)

    const card = w.get('[data-testid="cand-s1-0"]')
    const links = card.findAll('a').map((a) => a.text())
    expect(links).toContain('放大')
    expect(links).toContain('来源↗')

    await card.get('.cap').trigger('click')
    expect(chooseSpy).toHaveBeenCalledWith('s1', 'img1')
  })

  it('shows the outline section summary above the candidates', async () => {
    const project = makeProject()
    project.outline = {
      title: '标题',
      subtitle: '',
      angle: '',
      audience: '',
      targetWords: 2000,
      sections: [
        {
          id: 's1',
          heading: '第一节',
          summary: '本节讲清楚事件起因和关键时间线',
          points: [],
          sourceIndexes: [],
          imageHint: '',
          wordBudget: 400,
        },
      ],
    }
    const { w } = await setup(project)

    expect(w.get('[data-testid="ill-summary"]').text()).toBe('本节讲清楚事件起因和关键时间线')
  })

  it('expands the full chapter content when clicking the excerpt', async () => {
    const project = makeProject()
    project.article!.sections[0].markdown =
      '## 第一节\n\n**重点**内容，后面还有更多正文。\n\n- 要点一\n- 要点二'
    const { w } = await setup(project)

    expect(w.find('[data-testid="ill-full"]').exists()).toBe(false)
    const toggle = w.get('[data-testid="ill-summary"]')
    expect(toggle.attributes('aria-expanded')).toBe('false')

    await toggle.trigger('click')

    const full = w.get('[data-testid="ill-full"]')
    expect(full.text()).toContain('重点内容，后面还有更多正文。')
    expect(full.find('strong').text()).toBe('重点')
    expect(full.findAll('li').map((li) => li.text())).toEqual(['要点一', '要点二'])
    expect(toggle.attributes('aria-expanded')).toBe('true')

    await toggle.trigger('click')
    expect(w.find('[data-testid="ill-full"]').exists()).toBe(false)
  })

  it('expands the full article section even when the outline summary is shown', async () => {
    const project = makeProject()
    project.article!.sections[0].markdown = '## 第一节\n\n完整章节正文。'
    project.outline = {
      title: '标题',
      subtitle: '',
      angle: '',
      audience: '',
      targetWords: 2000,
      sections: [
        {
          id: 's1',
          heading: '第一节',
          summary: '本节摘要',
          points: [],
          sourceIndexes: [],
          imageHint: '',
          wordBudget: 400,
        },
      ],
    }
    const { w } = await setup(project)

    await w.get('[data-testid="ill-summary"]').trigger('click')
    expect(w.get('[data-testid="ill-full"]').text()).toContain('完整章节正文。')
    expect(w.get('[data-testid="ill-summary"]').text()).toBe('本节摘要')
  })

  it('falls back to a plain-text excerpt of the article section when outline is missing', async () => {
    const project = makeProject()
    project.article!.sections[0].markdown =
      '## 第一节\n\n**重点**内容见[链接](https://example.com)，后面还有更多正文。'
    const { w } = await setup(project)

    const text = w.get('[data-testid="ill-summary"]').text()
    expect(text).toBe('重点内容见链接，后面还有更多正文。')
    expect(text).not.toContain('**')
    expect(text).not.toContain('##')
  })

  it('opens the full research image gallery and picks an image from it', async () => {
    const project = makeProject()
    project.research = {
      topic: '选题',
      angles: [],
      sources: [],
      digest: null,
      degraded: false,
      note: '',
      images: [
        { id: 'r1', imageUrl: '/assets/a.jpg', caption: '已有候选图', siteName: 'a.com' },
        { id: 'r2', imageUrl: '/assets/c.jpg', caption: '资料图三', siteName: 'c.com', width: 900, height: 600 },
        { id: 'r3', imageUrl: '/assets/d.jpg', caption: '资料图四', siteName: 'd.com' },
      ],
    }
    const { w, projects, ui } = await setup(project)
    const chooseSpy = vi.spyOn(projects, 'chooseImage').mockResolvedValue(project)
    const pickSpy = vi.spyOn(projects, 'pickImage').mockResolvedValue(project)

    const open = w.get('[data-testid="open-gallery-s1"]')
    expect(open.text()).toContain('选图（3）')
    await open.trigger('click')

    const modal = w.get('[data-testid="image-gallery-modal"]')
    expect(modal.text()).toContain('资料图库（3）')
    expect(modal.findAll('.gallery-img').length).toBe(3)

    await w.get('[data-testid="gallery-search"]').setValue('资料图三')
    expect(modal.findAll('.gallery-img').length).toBe(1)

    // 已在候选中的图片直接选用现有候选
    await w.get('[data-testid="gallery-img-0"]').trigger('click')
    expect(pickSpy).toHaveBeenCalledWith('s1', '/assets/c.jpg')
    expect(w.find('[data-testid="image-gallery-modal"]').exists()).toBe(false)
    expect(ui.toast?.message).toContain('已选用资料图片')

    // 候选列表里的图片点击时复用已有候选 id
    await w.get('[data-testid="open-gallery-s1"]').trigger('click')
    await w.get('[data-testid="gallery-img-0"]').trigger('click')
    expect(chooseSpy).toHaveBeenCalledWith('s1', 'img1')
  })

  it('edits the caption of the chosen image', async () => {
    const project = makeProject()
    project.illustrations!.sections[0].chosenId = 'img1'
    const { w, projects, ui } = await setup(project)
    const updateSpy = vi.spyOn(projects, 'updateCaption').mockResolvedValue(project)

    await w.get('[data-testid="edit-caption-s1"]').trigger('click')
    expect(w.find('[data-testid="caption-modal"]').exists()).toBe(true)
    const input = w.get('[data-testid="caption-input"]')
    expect((input.element as HTMLTextAreaElement).value).toBe('图一')

    await input.setValue(' 修改后的图注 ')
    await w.get('[data-testid="caption-save"]').trigger('click')

    expect(updateSpy).toHaveBeenCalledWith('s1', 'img1', '修改后的图注')
    expect(w.find('[data-testid="caption-modal"]').exists()).toBe(false)
    expect(ui.toast?.message).toContain('图注已更新')
  })

  it('hides the caption editor until an image is chosen', async () => {
    const { w } = await setup(makeProject())
    expect(w.find('[data-testid="edit-caption-s1"]').exists()).toBe(false)
  })
})

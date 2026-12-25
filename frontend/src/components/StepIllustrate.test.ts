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
})

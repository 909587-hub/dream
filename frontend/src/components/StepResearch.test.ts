// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useProjectsStore } from '../stores/projects'
import type { Project } from '../types/project'
import StepResearch from './StepResearch.vue'

function makeProject(research: Project['research']): Project {
  return {
    id: 'p1',
    topic: 'AI 芯片',
    notes: '',
    requirements: { words: 2000, extra: '' },
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    step: 1,
    research,
    outline: null,
    article: null,
    illustrations: null,
    layout: null,
    cover: null,
  }
}

function setup(project: Project) {
  const pinia = createPinia()
  setActivePinia(pinia)
  useProjectsStore().current = project
  return mount(StepResearch, { props: { project }, global: { plugins: [pinia] } })
}

describe('StepResearch', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('shows saved full text and locally saved images', () => {
    const project = makeProject({
      topic: 'AI 芯片',
      angles: ['AI 芯片 进展'],
      degraded: false,
      note: '',
      digest: null,
      sources: [
        {
          title: '来源一',
          url: 'https://news.example.com/a',
          snippet: '摘要一',
          site: 'news.example.com',
          angle: 'AI 芯片 进展',
          content: '第一段完整正文。\n\n第二段完整正文。',
          contentStatus: 'ok',
          contentLength: 15,
          contentTruncated: false,
        },
        {
          title: '来源二',
          url: 'https://news.example.com/b',
          snippet: '摘要二',
          site: 'news.example.com',
          contentStatus: 'failed',
          contentError: 'HTTP 403',
        },
      ],
      images: [
        {
          id: 'img1',
          imageUrl: '/assets/research-img1.png',
          remoteUrl: 'https://cdn.example.com/a.png',
          saved: true,
          sourceIndex: 0,
          caption: '现场图',
          siteName: 'news.example.com',
          width: 1200,
          height: 800,
        },
      ],
    })
    const w = setup(project)
    const items = w.findAll('[data-testid="source-item"]')
    expect(items).toHaveLength(2)
    expect(items[0].text()).toContain('全文已保存 15 字')
    expect(items[0].find('details').exists()).toBe(true)
    expect(items[0].get('.src-content').text()).toContain('第一段完整正文。')
    expect(items[0].findAll('.src-img')).toHaveLength(1)
    expect(items[0].get('.src-img img').attributes('src')).toBe('/assets/research-img1.png')
    expect(items[1].text()).toContain('全文抓取失败')
    expect(items[1].text()).toContain('HTTP 403')
    expect(items[1].findAll('.src-img')).toHaveLength(0)

    const gallery = w.get('[data-testid="research-images"]')
    expect(gallery.text()).toContain('已保存配图（1）')
    expect(gallery.get('img').attributes('src')).toBe('/assets/research-img1.png')
    expect(gallery.text()).toContain('现场图')
    expect(gallery.text()).toContain('资料 [0]')
  })

  it('hides the image card when no images were saved', () => {
    const project = makeProject({
      topic: 'AI 芯片',
      angles: ['AI 芯片 进展'],
      degraded: false,
      note: '',
      digest: null,
      sources: [],
      images: [],
    })
    const w = setup(project)
    expect(w.find('[data-testid="research-images"]').exists()).toBe(false)
  })
})

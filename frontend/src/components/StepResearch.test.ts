// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { useJobStore } from '../stores/job'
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
        {
          title: '来源三',
          url: 'https://mirror.example.com/a',
          snippet: '摘要三',
          site: 'news.example.com',
          contentStatus: 'duplicate',
          contentError: '与第 1 篇资料正文相同',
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
    expect(items).toHaveLength(3)
    expect(items[0].text()).toContain('全文已保存 15 字')
    expect(items[0].find('details').exists()).toBe(true)
    expect(items[0].get('.src-content').text()).toContain('第一段完整正文。')
    expect(items[0].findAll('.src-img')).toHaveLength(1)
    expect(items[0].get('.src-img img').attributes('src')).toBe('/assets/research-img1.png')
    expect(items[1].text()).toContain('全文抓取失败')
    expect(items[1].text()).toContain('HTTP 403')
    expect(items[1].findAll('.src-img')).toHaveLength(0)
    expect(items[2].text()).toContain('正文与其他资料重复')
    expect(items[2].text()).toContain('与第 1 篇资料正文相同')
    expect(items[2].find('details').exists()).toBe(false)

    const gallery = w.get('[data-testid="research-images"]')
    expect(gallery.text()).toContain('已保存配图（1）')
    expect(gallery.get('img').attributes('src')).toBe('/assets/research-img1.png')
    expect(gallery.text()).toContain('现场图')
    expect(gallery.text()).toContain('资料 [0]')
  })

  it('prefills gap input and posts gap supplement params', async () => {
    const project = makeProject({
      topic: 'AI 芯片',
      angles: ['AI 芯片 进展'],
      degraded: false,
      note: '',
      digest: {
        summary: '概述',
        angles: [],
        facts: [],
        quotes: [],
        gaps: ['缺少市场份额', '缺少价格'],
      },
      sources: [],
      images: [],
    })
    const w = setup(project)
    const gapInput = w.get('[data-testid="gap-input"]').element as HTMLTextAreaElement
    expect(gapInput.value).toBe('缺少市场份额\n缺少价格')

    const runSpy = vi.fn().mockResolvedValue(undefined)
    useJobStore().run = runSpy
    await w.get('[data-testid="run-gap-search"]').trigger('click')
    await flushPromises()
    expect(runSpy).toHaveBeenCalledWith('p1', 'research', expect.objectContaining({
      mode: 'gaps',
      gaps: ['缺少市场份额', '缺少价格'],
    }))
  })

  it('falls back to digest gaps when the gap input is cleared', async () => {
    const project = makeProject({
      topic: 'AI 芯片',
      angles: [],
      degraded: false,
      note: '',
      digest: { summary: 's', angles: [], facts: [], quotes: [], gaps: ['缺少数据'] },
      sources: [],
      images: [],
    })
    const w = setup(project)
    const runSpy = vi.fn().mockResolvedValue(undefined)
    useJobStore().run = runSpy
    useProjectsStore().refresh = vi.fn().mockResolvedValue(undefined)
    await w.get('[data-testid="gap-input"]').setValue('   ')
    await w.get('[data-testid="run-gap-search"]').trigger('click')
    await flushPromises()
    expect(runSpy).toHaveBeenCalledWith('p1', 'research', expect.objectContaining({
      mode: 'gaps',
    }))
    expect(runSpy.mock.calls[0][2].gaps).toBeUndefined()
  })

  it('adds a manual source from a pasted link and clears the form', async () => {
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
    const runSpy = vi.fn().mockResolvedValue(undefined)
    useJobStore().run = runSpy
    useProjectsStore().refresh = vi.fn().mockResolvedValue(undefined)
    await w.get('[data-testid="manual-url"]').setValue('https://manual.example.com/a')
    await w.get('[data-testid="manual-title"]').setValue('手写标题')
    await w.get('[data-testid="add-manual-source"]').trigger('click')
    await flushPromises()
    expect(runSpy).toHaveBeenCalledWith('p1', 'research', expect.objectContaining({
      mode: 'manual',
      manual: { url: 'https://manual.example.com/a', title: '手写标题', content: '' },
    }))
    const url = w.get('[data-testid="manual-url"]').element as HTMLInputElement
    expect(url.value).toBe('')
  })

  it('warns instead of running when the manual source is empty', async () => {
    const project = makeProject({
      topic: 'AI 芯片',
      angles: [],
      degraded: false,
      note: '',
      digest: null,
      sources: [],
      images: [],
    })
    const w = setup(project)
    const runSpy = vi.fn().mockResolvedValue(undefined)
    useJobStore().run = runSpy
    await w.get('[data-testid="add-manual-source"]').trigger('click')
    await flushPromises()
    expect(runSpy).not.toHaveBeenCalled()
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

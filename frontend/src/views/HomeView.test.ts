// @vitest-environment jsdom
import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as topicsApi from '../api/topics'
import type { TopicSuggestResult } from '../api/topics'
import { useUiStore } from '../stores/ui'
import HomeView from './HomeView.vue'

vi.mock('../api/topics', () => ({
  suggestTopics: vi.fn(),
}))

function makeResult(overrides: Partial<TopicSuggestResult> = {}): TopicSuggestResult {
  return {
    industry: '人工智能',
    topics: [
      {
        title: '国产算力落地：从租赁价格看推理成本',
        angle: '成本结构',
        reason: '检索到多篇降价报道，读者关心谁在买单',
        keywords: ['算力', '推理成本'],
        sourceIndexes: [0, 2],
      },
      {
        title: '端侧大模型的下一战',
        angle: '竞争格局',
        reason: '两家厂商同期发布新品',
        keywords: [],
        sourceIndexes: [1],
      },
    ],
    sources: [
      {
        title: '算力租赁价格半年走势分析',
        url: 'https://a.test/news/1',
        snippet: '摘要一',
        site: 'a.test',
        date: '2026-12-01',
        category: '权威新闻',
        index: 0,
      },
      {
        title: '国产 AI 芯片发布会实录',
        url: 'https://b.test/news/2',
        snippet: '摘要二',
        site: 'b.test',
        category: '官方网站',
        index: 1,
      },
      {
        title: '热议：推理成本还能降多少',
        url: 'https://c.test/post/3',
        snippet: '摘要三',
        site: 'c.test',
        date: '2026-12-10',
        category: '社交平台',
        index: 2,
      },
    ],
    degraded: false,
    note: '',
    generatedAt: '2026-12-21T00:00:00.000Z',
    ...overrides,
  }
}

async function setup() {
  const pinia = createPinia()
  setActivePinia(pinia)
  const ui = useUiStore()
  const w = mount(HomeView, {
    global: { plugins: [pinia], stubs: { RouterLink: RouterLinkStub } },
  })
  return { w, ui }
}

describe('HomeView topic suggestions', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('requires an industry before searching', async () => {
    const { w, ui } = await setup()
    await w.get('[data-testid="suggest-topics"]').trigger('click')
    expect(topicsApi.suggestTopics).not.toHaveBeenCalled()
    expect(ui.toast?.message).toBe('请先选择或输入一个行业')
    expect(ui.toast?.isErr).toBe(true)
  })

  it('suggests topics for the chosen industry and renders reasons, keywords and sources', async () => {
    vi.mocked(topicsApi.suggestTopics).mockResolvedValue(makeResult())
    const { w } = await setup()
    await w.get('[data-testid="industry-input"]').setValue(' 人工智能 ')
    await w.get('[data-testid="suggest-topics"]').trigger('click')
    await flushPromises()

    expect(topicsApi.suggestTopics).toHaveBeenCalledWith('人工智能')
    expect(w.get('[data-testid="topic-list"]').text()).toContain('人工智能 · 最新选题推荐')
    expect(w.get('[data-testid="topic-list"]').text()).toContain('基于 3 条实时检索资料')
    const items = w.findAll('[data-testid="topic-item"]')
    expect(items).toHaveLength(2)

    const first = items[0]!
    expect(first.text()).toContain('国产算力落地：从租赁价格看推理成本')
    expect(first.text()).toContain('切入角度：成本结构')
    expect(first.text()).toContain('检索到多篇降价报道')
    expect(first.findAll('.tag').map((t) => t.text())).toEqual(['算力', '推理成本'])
    const links = first.findAll('.rec-src a')
    expect(links).toHaveLength(2)
    expect(links[0]!.attributes('href')).toBe('https://a.test/news/1')
    expect(links[1]!.attributes('href')).toBe('https://c.test/post/3')
    expect(first.findAll('.rec-src .cat').map((c) => c.text())).toEqual([
      '权威新闻',
      '社交平台',
    ])
    expect(first.text()).toContain('a.test · 2026-12-01')
    // 第二条只引用一条资料
    expect(items[1]!.findAll('.rec-src')).toHaveLength(1)
    expect(items[1]!.find('.tags').exists()).toBe(false)
  })

  it('uses a suggested topic to prefill the new-topic modal', async () => {
    vi.mocked(topicsApi.suggestTopics).mockResolvedValue(makeResult())
    const { w, ui } = await setup()
    await w.get('[data-testid="industry-input"]').setValue('人工智能')
    await w.get('[data-testid="suggest-topics"]').trigger('click')
    await flushPromises()

    await w.get('[data-testid="use-topic-0"]').trigger('click')
    expect(ui.newTopicOpen).toBe(true)
    expect(ui.newTopicPrefill?.topic).toBe('国产算力落地：从租赁价格看推理成本')
    expect(ui.newTopicPrefill?.notes).toBe(
      [
        '切入角度：成本结构',
        '选题理由：检索到多篇降价报道，读者关心谁在买单',
        '参考来源：',
        '- 算力租赁价格半年走势分析 https://a.test/news/1',
        '- 热议：推理成本还能降多少 https://c.test/post/3',
      ].join('\n'),
    )
  })

  it('shows the degraded note and empty state when no topics are returned', async () => {
    vi.mocked(topicsApi.suggestTopics).mockResolvedValue(
      makeResult({
        topics: [],
        sources: [],
        degraded: true,
        note: '当前为占位资料，前往 https://example.com/open 开通',
      }),
    )
    const { w } = await setup()
    await w.get('[data-testid="industry-input"]').setValue('未知行业')
    await w.get('[data-testid="suggest-topics"]').trigger('click')
    await flushPromises()
    expect(w.get('[data-testid="degraded-note"]').text()).toContain('当前为占位资料')
    expect(w.get('[data-testid="degraded-note"] a').attributes('href')).toBe(
      'https://example.com/open',
    )
    expect(w.get('[data-testid="topic-empty"]').text()).toContain('没有找到可推荐的选题')
    expect(w.find('[data-testid="topic-list"]').exists()).toBe(false)
  })

  it('shows an error message when the request fails', async () => {
    vi.mocked(topicsApi.suggestTopics).mockRejectedValue(new Error('检索服务暂不可用'))
    const { w } = await setup()
    await w.get('[data-testid="industry-input"]').setValue('人工智能')
    await w.get('[data-testid="suggest-topics"]').trigger('click')
    await flushPromises()
    expect(w.get('[data-testid="topic-error"]').text()).toBe('检索服务暂不可用')
  })

  it('shows the loading state and ignores duplicate clicks while searching', async () => {
    let resolve!: (value: TopicSuggestResult) => void
    vi.mocked(topicsApi.suggestTopics).mockReturnValue(
      new Promise<TopicSuggestResult>((r) => {
        resolve = r
      }),
    )
    const { w } = await setup()
    await w.get('[data-testid="industry-input"]').setValue('人工智能')
    await w.get('[data-testid="suggest-topics"]').trigger('click')
    const btn = w.get('[data-testid="suggest-topics"]')
    expect(btn.attributes('disabled')).toBeDefined()
    expect(btn.text()).toBe('正在搜索…')
    expect(w.text()).toContain('正在实时搜索「人工智能」的最新动态…')
    await btn.trigger('click')
    expect(topicsApi.suggestTopics).toHaveBeenCalledTimes(1)
    resolve(makeResult())
    await flushPromises()
    expect(w.find('[data-testid="topic-item"]').exists()).toBe(true)
    expect(w.get('[data-testid="suggest-topics"]').text()).toBe('搜索最新动态')
  })
})

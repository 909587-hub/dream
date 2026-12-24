// @vitest-environment jsdom
import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as topicsApi from '../api/topics'
import type { SuggestedTopic, TopicProfile, TopicSuggestResult } from '../api/topics'
import { useUiStore } from '../stores/ui'
import HomeView from './HomeView.vue'

vi.mock('../api/topics', () => ({
  suggestTopics: vi.fn(),
  getTopicProfile: vi.fn(),
  saveTopicProfile: vi.fn(),
  getTopicHistoryStats: vi.fn(),
  planTopics: vi.fn(),
}))

function emptyHistoryStats() {
  return {
    stats: {
      totalProjects: 0,
      withMeta: 0,
      avgScore: null,
      byFramework: [],
      byType: [],
      topKeywords: [],
    },
  }
}

function makeProfile(overrides: Partial<TopicProfile> = {}): TopicProfile {
  return {
    directions: [],
    target_reader: '',
    content_style: '热点',
    blacklist: [],
    evergreen_topics: [],
    default_include_hot: false,
    max_topics: 10,
    ...overrides,
  }
}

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
    hotClusters: [
      {
        title: '算力降价热议',
        members: [{ title: '算力降价热议', source: '微博', rank: 1, hot: 100, url: 'https://weibo.test/1' }],
        sourceCount: 2,
        bestRank: 1,
        heat: 9.0,
        url: 'https://weibo.test/1',
      },
    ],
    stats: {
      candidates: 3,
      kept: 2,
      filteredBlacklist: 1,
      filteredDuplicate: 2,
      hotClusters: 1,
    },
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
  await flushPromises()
  return { w, ui }
}

describe('HomeView topic suggestions', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(topicsApi.getTopicProfile).mockResolvedValue({ profile: makeProfile() })
    vi.mocked(topicsApi.getTopicHistoryStats).mockResolvedValue(emptyHistoryStats())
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

    expect(topicsApi.suggestTopics).toHaveBeenCalledWith('人工智能', { includeHot: false })
    expect(w.get('[data-testid="topic-list"]').text()).toContain('人工智能 · 最新选题推荐')
    expect(w.get('[data-testid="topic-stats"]').text()).toBe(
      '检索资料 3 条 · 热榜话题 1 个 · 淘汰 3 条',
    )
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
    expect(ui.newTopicPrefill?.topicMeta).toEqual({
      keywords: ['算力', '推理成本'],
      type: 'hot',
      framework: '',
      score: undefined,
    })
  })

  it('shows profile summary and sends includeHot when the checkbox is checked', async () => {
    vi.mocked(topicsApi.getTopicProfile).mockResolvedValue({
      profile: makeProfile({
        directions: ['AI', '职场'],
        target_reader: '职场人',
        content_style: '干货',
        default_include_hot: true,
      }),
    })
    vi.mocked(topicsApi.suggestTopics).mockResolvedValue(makeResult())
    const { w } = await setup()
    expect(w.get('[data-testid="profile-summary"]').text()).toBe('AI / 职场 · 职场人 · 干货')
    const checkbox = w.get('[data-testid="include-hot"]').element as HTMLInputElement
    expect(checkbox.checked).toBe(true)
    await w.get('[data-testid="industry-input"]').setValue('人工智能')
    await w.get('[data-testid="suggest-topics"]').trigger('click')
    await flushPromises()
    expect(topicsApi.suggestTopics).toHaveBeenCalledWith('人工智能', { includeHot: true })
  })

  it('renders rich topic cards with type, score, breakdown, meta, history and hot links', async () => {
    const rich: SuggestedTopic = {
      id: 't1',
      type: 'hot',
      title: '结合热榜的选题',
      titleCandidates: ['候选标题一', '候选标题二'],
      angle: '主角度',
      angles: ['主角度', '备选角度'],
      reason: '理由',
      keywords: ['算力'],
      sourceIndexes: [0],
      hotIndexes: [0],
      scores: { heat: 9, relevance: 9, angleValue: 8, styleBonus: 2, total: 9.3 },
      scoreReasons: { heat: '热榜', relevance: '', angleValue: '' },
      clickPotential: '高',
      framework: '热点解读型',
      workload: '低',
      outlinePreview: ['一、背景'],
      historyNote: '近 7 天已写过类似话题',
    }
    vi.mocked(topicsApi.suggestTopics).mockResolvedValue(makeResult({ topics: [rich] }))
    const { w } = await setup()
    await w.get('[data-testid="industry-input"]').setValue('人工智能')
    await w.get('[data-testid="suggest-topics"]').trigger('click')
    await flushPromises()

    const item = w.get('[data-testid="topic-item"]')
    expect(item.get('.rec-type').text()).toBe('🔥 热点')
    expect(item.text()).toContain('结合热榜的选题')
    expect(item.get('[data-testid="topic-score"]').text()).toBe('9.3 分')
    expect(item.get('[data-testid="topic-angles"]').text()).toContain('备选角度')
    expect(item.get('[data-testid="topic-titles"]').text()).toContain('候选标题二')
    const breakdown = item.get('[data-testid="topic-breakdown"]').text()
    expect(breakdown).toContain('热度 9')
    expect(breakdown).toContain('相关度 9')
    expect(breakdown).toContain('切入价值 8')
    expect(breakdown).toContain('风格加成 +2')
    const meta = item.get('[data-testid="topic-meta"]').text()
    expect(meta).toContain('推荐框架：热点解读型')
    expect(meta).toContain('点击潜力：高')
    expect(meta).toContain('工作量：低')
    expect(item.get('[data-testid="topic-history"]').text()).toBe('近 7 天已写过类似话题')
    const hot = item.findAll('.rec-src a')
    expect(hot.map((a) => a.attributes('href'))).toEqual([
      'https://a.test/news/1',
      'https://weibo.test/1',
    ])
    expect(item.text()).toContain('微博 · 热度 9.0')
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

  it('shuffles topics by passing the shown titles as exclude', async () => {
    vi.mocked(topicsApi.suggestTopics)
      .mockResolvedValueOnce(makeResult())
      .mockResolvedValueOnce(makeResult({ topics: [makeResult().topics[1]!] }))
    const { w } = await setup()
    await w.get('[data-testid="industry-input"]').setValue('人工智能')
    await w.get('[data-testid="suggest-topics"]').trigger('click')
    await flushPromises()
    await w.get('[data-testid="shuffle-topics"]').trigger('click')
    await flushPromises()
    expect(topicsApi.suggestTopics).toHaveBeenLastCalledWith('人工智能', {
      includeHot: false,
      exclude: ['国产算力落地：从租赁价格看推理成本', '端侧大模型的下一战'],
    })
    expect(w.findAll('[data-testid="topic-item"]')).toHaveLength(1)
  })

  it('renders history stats when there are past projects', async () => {
    vi.mocked(topicsApi.getTopicHistoryStats).mockResolvedValue({
      stats: {
        totalProjects: 5,
        withMeta: 4,
        avgScore: 8.2,
        byFramework: [
          { framework: '清单型', count: 3, avgScore: 8.5 },
          { framework: '痛点型', count: 1, avgScore: 7.0 },
        ],
        byType: [],
        topKeywords: [{ keyword: '算力', count: 3 }],
      },
    })
    const { w } = await setup()
    expect(w.get('[data-testid="history-stats"]').text()).toBe(
      '历史项目 5 篇 · 平均 8.2 分 · 常用框架 清单型 × 3',
    )
  })

  it('combines selected topics into one card and prefills the new-topic modal', async () => {
    vi.mocked(topicsApi.suggestTopics).mockResolvedValue(makeResult())
    vi.mocked(topicsApi.planTopics).mockResolvedValue({
      mode: 'combine',
      topic: {
        title: '合并后的新选题',
        titleCandidates: [],
        angle: '综合角度',
        angles: ['综合角度'],
        reason: '把两条线索合起来看',
        keywords: ['算力'],
        framework: '对比型',
        clickPotential: '高',
        workload: '中',
        outlinePreview: [],
        sourceTopics: ['国产算力落地：从租赁价格看推理成本', '端侧大模型的下一战'],
      },
      series: [],
      degraded: false,
      note: '',
      generatedAt: '2026-12-23T00:00:00.000Z',
    })
    const { w, ui } = await setup()
    await w.get('[data-testid="industry-input"]').setValue('人工智能')
    await w.get('[data-testid="suggest-topics"]').trigger('click')
    await flushPromises()

    expect(w.get('[data-testid="combine-topics"]').attributes('disabled')).toBeDefined()
    await w.get('[data-testid="select-topic-0"]').setValue(true)
    expect(w.get('[data-testid="combine-topics"]').attributes('disabled')).toBeDefined()
    await w.get('[data-testid="select-topic-1"]').setValue(true)
    await w.get('[data-testid="combine-topics"]').trigger('click')
    await flushPromises()

    expect(topicsApi.planTopics).toHaveBeenCalledWith({
      topics: [
        {
          title: '国产算力落地：从租赁价格看推理成本',
          angle: '成本结构',
          reason: '检索到多篇降价报道，读者关心谁在买单',
          keywords: ['算力', '推理成本'],
        },
        {
          title: '端侧大模型的下一战',
          angle: '竞争格局',
          reason: '两家厂商同期发布新品',
          keywords: [],
        },
      ],
      mode: 'combine',
      industry: '人工智能',
    })
    const panel = w.get('[data-testid="plan-result"]')
    expect(panel.text()).toContain('合并后的新选题')
    expect(panel.text()).toContain('综合角度')
    expect(panel.text()).toContain('推荐框架：对比型')

    await w.get('[data-testid="use-plan-topic"]').trigger('click')
    expect(ui.newTopicPrefill?.topic).toBe('合并后的新选题')
    expect(ui.newTopicPrefill?.notes).toContain('合并自：')
    expect(ui.newTopicPrefill?.topicMeta).toEqual({
      keywords: ['算力'],
      type: 'hot',
      framework: '对比型',
    })
  })

  it('splits selected topics into a series with the requested part count', async () => {
    vi.mocked(topicsApi.suggestTopics).mockResolvedValue(makeResult())
    vi.mocked(topicsApi.planTopics).mockResolvedValue({
      mode: 'series',
      topic: null,
      series: [
        { index: 1, title: '第一篇', angle: '入门', reason: '先讲背景', keywords: ['算力'], outlinePreview: [] },
        { index: 2, title: '第二篇', angle: '进阶', reason: '再看竞争', keywords: [], outlinePreview: [] },
      ],
      degraded: false,
      note: '',
      generatedAt: '2026-12-23T00:00:00.000Z',
    })
    const { w, ui } = await setup()
    await w.get('[data-testid="industry-input"]').setValue('人工智能')
    await w.get('[data-testid="suggest-topics"]').trigger('click')
    await flushPromises()
    await w.get('[data-testid="select-topic-0"]').setValue(true)
    await w.get('[data-testid="select-topic-1"]').setValue(true)
    await w.get('[data-testid="series-parts"]').setValue('3')
    await w.get('[data-testid="series-topics"]').trigger('click')
    await flushPromises()

    expect(topicsApi.planTopics).toHaveBeenLastCalledWith(
      expect.objectContaining({ mode: 'series', parts: 3 }),
    )
    const items = w.findAll('[data-testid="series-item"]')
    expect(items).toHaveLength(2)
    expect(items[1]!.text()).toContain('2. 第二篇')
    await w.get('[data-testid="use-series-1"]').trigger('click')
    expect(ui.newTopicPrefill?.topic).toBe('第二篇')
    expect(ui.newTopicPrefill?.notes).toBe('切入角度：进阶\n本篇定位：再看竞争')
  })

  it('shows an error when planning fails', async () => {
    vi.mocked(topicsApi.suggestTopics).mockResolvedValue(makeResult())
    vi.mocked(topicsApi.planTopics).mockRejectedValue(new Error('规划服务暂不可用'))
    const { w } = await setup()
    await w.get('[data-testid="industry-input"]').setValue('人工智能')
    await w.get('[data-testid="suggest-topics"]').trigger('click')
    await flushPromises()
    await w.get('[data-testid="select-topic-0"]').setValue(true)
    await w.get('[data-testid="select-topic-1"]').setValue(true)
    await w.get('[data-testid="combine-topics"]').trigger('click')
    await flushPromises()
    expect(w.get('[data-testid="topic-error"]').text()).toBe('规划服务暂不可用')
  })

  it('hides history stats when there are no projects', async () => {
    const { w } = await setup()
    expect(w.find('[data-testid="history-stats"]').exists()).toBe(false)
  })
})

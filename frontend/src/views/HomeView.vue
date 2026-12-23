<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { getTopicProfile, suggestTopics } from '../api/topics'
import type {
  HotCluster,
  SuggestedTopic,
  TopicProfile,
  TopicSource,
  TopicSuggestResult,
} from '../api/topics'
import DegradedNote from '../components/DegradedNote.vue'
import TopicProfileModal from '../components/TopicProfileModal.vue'
import { useProjectsStore } from '../stores/projects'
import { useUiStore } from '../stores/ui'

const INDUSTRIES = [
  '人工智能',
  '半导体',
  '新能源汽车',
  '消费电子',
  '互联网',
  '航空航天',
  '生物医药',
  '金融财经',
  '能源电力',
  '房地产',
  '智能制造',
  '文化娱乐',
  '游戏',
  '美妆',
  '食品饮料',
  '旅游',
  '教育',
  '农业',
  '体育',
  '汽车',
]

const TYPE_LABELS: Record<string, string> = {
  hot: '🔥 热点',
  evergreen: '🌲 常青',
  highfreq: '📈 高频',
}

function defaultProfile(): TopicProfile {
  return {
    directions: [],
    target_reader: '',
    content_style: '热点',
    blacklist: [],
    evergreen_topics: [],
    default_include_hot: false,
    max_topics: 10,
  }
}

const projects = useProjectsStore()
const ui = useUiStore()
const recent = computed(() => projects.list.slice(0, 6))

const industry = ref('')
const loading = ref(false)
const error = ref('')
const result = ref<TopicSuggestResult | null>(null)
const includeHot = ref(false)
const profile = ref<TopicProfile>(defaultProfile())
const profileOpen = ref(false)

const profileSummary = computed(() => {
  const p = profile.value
  const parts: string[] = []
  if (p.directions?.length) parts.push(p.directions.join(' / '))
  if (p.target_reader) parts.push(p.target_reader)
  if (p.content_style) parts.push(p.content_style)
  return parts.length ? parts.join(' · ') : '未设置'
})

const statsText = computed(() => {
  const data = result.value
  if (!data) return ''
  const stats = data.stats
  const sources = stats?.candidates ?? data.sources.length
  const clusters = stats?.hotClusters ?? data.hotClusters?.length ?? 0
  const dropped = (stats?.filteredBlacklist ?? 0) + (stats?.filteredDuplicate ?? 0)
  return `检索资料 ${sources} 条 · 热榜话题 ${clusters} 个 · 淘汰 ${dropped} 条`
})

onMounted(async () => {
  try {
    const res = await getTopicProfile()
    profile.value = res.profile
    includeHot.value = Boolean(res.profile.default_include_hot)
  } catch {
    // 偏好读取失败不阻塞首页，使用默认配置
  }
})

async function suggest(): Promise<void> {
  const ind = industry.value.trim()
  if (!ind) {
    ui.notify('请先选择或输入一个行业', true)
    return
  }
  if (loading.value) return
  loading.value = true
  error.value = ''
  result.value = null
  try {
    result.value = await suggestTopics(ind, { includeHot: includeHot.value })
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

function sourcesOf(topic: SuggestedTopic): TopicSource[] {
  const data = result.value
  if (!data) return []
  return (topic.sourceIndexes || [])
    .map((i) => data.sources[i])
    .filter((s): s is TopicSource => Boolean(s))
}

function hotClustersOf(topic: SuggestedTopic): HotCluster[] {
  const data = result.value
  if (!data) return []
  return (topic.hotIndexes || [])
    .map((i) => (data.hotClusters || [])[i])
    .filter((c): c is HotCluster => Boolean(c))
}

function typeLabel(t: SuggestedTopic): string {
  return TYPE_LABELS[t.type || 'hot'] || TYPE_LABELS.hot!
}

function onProfileSaved(saved: TopicProfile): void {
  profile.value = saved
  includeHot.value = Boolean(saved.default_include_hot)
}

function useTopic(topic: SuggestedTopic): void {
  const srcs = sourcesOf(topic)
  const notes = [
    topic.angle ? `切入角度：${topic.angle}` : '',
    topic.reason ? `选题理由：${topic.reason}` : '',
    srcs.length ? `参考来源：\n${srcs.map((s) => `- ${s.title} ${s.url}`).join('\n')}` : '',
  ]
    .filter(Boolean)
    .join('\n')
  ui.openNewTopic({
    topic: topic.title,
    notes,
    topicMeta: {
      keywords: topic.keywords || [],
      type: topic.type || 'hot',
      framework: topic.framework || '',
      score: topic.scores?.total,
    },
  })
}
</script>

<template>
  <div class="home" data-testid="home-empty">
    <div class="home-inner">
      <header class="home-hero">
        <div>
          <h2>从一个选题开始</h2>
          <p>搜集资料 → 生成大纲 → 撰写正文 → 章节配图 → 排版 → 封面</p>
        </div>
        <button class="btn primary lg" data-testid="home-new-topic" @click="ui.openNewTopic()">
          + 新建选题
        </button>
      </header>

      <div class="home-grid">
        <section v-if="recent.length" class="card home-recent">
          <div class="side-title">最近的项目</div>
          <router-link
            v-for="p in recent"
            :key="p.id"
            class="home-recent-item"
            :to="{ name: 'workbench', params: { id: p.id } }"
          >
            <span class="t">{{ p.title || p.topic }}</span>
            <span class="m">{{ p.step + Number(!!p.topicConfirmed) }}/7</span>
          </router-link>
        </section>

        <section class="card rec" data-testid="topic-recommend">
          <datalist id="industryList">
            <option v-for="n in INDUSTRIES" :key="n" :value="n"></option>
          </datalist>
          <div class="rec-top">
            <h3>选题推荐</h3>
            <div class="rec-pref">
              <span class="rec-pref-sum" data-testid="profile-summary">{{ profileSummary }}</span>
              <button class="btn sm" data-testid="open-profile" @click="profileOpen = true">
                选题偏好
              </button>
            </div>
          </div>
          <p class="desc">
            选一个行业，实时搜索官网、社交平台和权威新闻的最新动态，推荐值得写的选题。
          </p>
          <div class="rec-bar">
            <input
              v-model="industry"
              list="industryList"
              data-testid="industry-input"
              placeholder="选择或输入一个行业，例如：人工智能"
              @keydown.enter.prevent="suggest"
            />
            <button
              class="btn primary"
              data-testid="suggest-topics"
              :disabled="loading"
              @click="suggest"
            >
              {{ loading ? '正在搜索…' : '搜索最新动态' }}
            </button>
          </div>
          <label class="check-line rec-hot-check">
            <input v-model="includeHot" data-testid="include-hot" type="checkbox" />
            参考全网热榜
          </label>
        </section>
      </div>

      <div v-if="loading" class="home-results">
        <div class="card">
          <div class="prog" style="margin: 0">
            <span class="spin"></span>
            <span>正在实时搜索「{{ industry.trim() }}」的最新动态…</span>
          </div>
        </div>
      </div>
      <div v-else-if="error" class="note err" data-testid="topic-error">{{ error }}</div>
      <div v-else-if="result" class="home-results">
        <DegradedNote :degraded="result.degraded" :note="result.note" />
        <div v-if="!result.topics.length" class="note" data-testid="topic-empty">
          没有找到可推荐的选题，换个行业或关键词试试。
        </div>
        <div v-else class="card" data-testid="topic-list">
          <h3>{{ result.industry }} · 最新选题推荐</h3>
          <p class="desc" data-testid="topic-stats">
            {{ statsText }}
          </p>
          <div class="rec-list">
            <div
              v-for="(t, i) in result.topics"
              :key="t.id || i"
              class="rec-item"
              data-testid="topic-item"
            >
              <div class="rec-hd">
                <div class="rec-title">
                  <span class="rec-type" :data-type="t.type || 'hot'">{{ typeLabel(t) }}</span>
                  {{ t.title }}
                  <span v-if="t.scores" class="rec-score" data-testid="topic-score">
                    {{ t.scores.total.toFixed(1) }} 分
                  </span>
                </div>
                <button class="btn sm" :data-testid="`use-topic-${i}`" @click="useTopic(t)">
                  用这个选题 →
                </button>
              </div>
              <div v-if="t.angle" class="rec-angle">切入角度：{{ t.angle }}</div>
              <div v-if="t.reason" class="rec-reason">{{ t.reason }}</div>

              <details v-if="t.angles && t.angles.length > 1" class="rec-more" data-testid="topic-angles">
                <summary>更多切入角度（{{ t.angles.length }}）</summary>
                <ul>
                  <li v-for="a in t.angles" :key="a">{{ a }}</li>
                </ul>
              </details>
              <details
                v-if="t.titleCandidates && t.titleCandidates.length"
                class="rec-more"
                data-testid="topic-titles"
              >
                <summary>标题候选（{{ t.titleCandidates.length }}）</summary>
                <ul>
                  <li v-for="c in t.titleCandidates" :key="c">{{ c }}</li>
                </ul>
              </details>

              <div v-if="t.scores" class="rec-scores" data-testid="topic-breakdown">
                <span>热度 {{ t.scores.heat }}</span>
                <span>相关度 {{ t.scores.relevance }}</span>
                <span>切入价值 {{ t.scores.angleValue }}</span>
                <span :class="{ muted: !t.scores.styleBonus }">
                  风格加成 +{{ t.scores.styleBonus }}
                </span>
              </div>

              <div
                v-if="t.framework || t.clickPotential || t.workload"
                class="rec-meta"
                data-testid="topic-meta"
              >
                <span v-if="t.framework">推荐框架：{{ t.framework }}</span>
                <span v-if="t.clickPotential">点击潜力：{{ t.clickPotential }}</span>
                <span v-if="t.workload">工作量：{{ t.workload }}</span>
              </div>

              <div v-if="t.historyNote" class="note warn rec-history" data-testid="topic-history">
                {{ t.historyNote }}
              </div>

              <div v-if="t.keywords.length" class="tags">
                <span v-for="k in t.keywords" :key="k" class="tag">{{ k }}</span>
              </div>
              <div v-if="sourcesOf(t).length" class="rec-srcs">
                <div v-for="s in sourcesOf(t)" :key="s.index ?? s.url" class="rec-src">
                  <span class="cat">{{ s.category || '来源' }}</span>
                  <a :href="s.url" target="_blank" rel="noreferrer">{{ s.title || s.url }}</a>
                  <span class="meta">{{ s.site }}{{ s.date ? ` · ${s.date}` : '' }}</span>
                </div>
              </div>
              <div v-if="hotClustersOf(t).length" class="rec-srcs">
                <div v-for="(c, ci) in hotClustersOf(t)" :key="ci" class="rec-src">
                  <span class="cat hot">热榜</span>
                  <a :href="c.url" target="_blank" rel="noreferrer">{{ c.title }}</a>
                  <span class="meta">
                    {{ c.members.map((m) => m.source).join(' / ') }} · 热度 {{ c.heat.toFixed(1) }}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <TopicProfileModal
      :open="profileOpen"
      :profile="profile"
      @close="profileOpen = false"
      @saved="onProfileSaved"
    />
  </div>
</template>

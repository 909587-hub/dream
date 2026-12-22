<script setup lang="ts">
import { computed, ref } from 'vue'
import { suggestTopics } from '../api/topics'
import type { SuggestedTopic, TopicSource, TopicSuggestResult } from '../api/topics'
import DegradedNote from '../components/DegradedNote.vue'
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

const projects = useProjectsStore()
const ui = useUiStore()
const recent = computed(() => projects.list.slice(0, 6))

const industry = ref('')
const loading = ref(false)
const error = ref('')
const result = ref<TopicSuggestResult | null>(null)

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
    result.value = await suggestTopics(ind)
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

function useTopic(topic: SuggestedTopic): void {
  const srcs = sourcesOf(topic)
  const notes = [
    topic.angle ? `切入角度：${topic.angle}` : '',
    topic.reason ? `选题理由：${topic.reason}` : '',
    srcs.length ? `参考来源：\n${srcs.map((s) => `- ${s.title} ${s.url}`).join('\n')}` : '',
  ]
    .filter(Boolean)
    .join('\n')
  ui.openNewTopic({ topic: topic.title, notes })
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
          <h3>选题推荐</h3>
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
          <p class="desc">
            基于 {{ result.sources.length }} 条实时检索资料（权威新闻 / 官方网站 / 社交平台）生成，点击「用这个选题」可带入新建。
          </p>
          <div class="rec-list">
            <div
              v-for="(t, i) in result.topics"
              :key="i"
              class="rec-item"
              data-testid="topic-item"
            >
              <div class="rec-hd">
                <div class="rec-title">{{ t.title }}</div>
                <button class="btn sm" :data-testid="`use-topic-${i}`" @click="useTopic(t)">
                  用这个选题 →
                </button>
              </div>
              <div v-if="t.angle" class="rec-angle">切入角度：{{ t.angle }}</div>
              <div v-if="t.reason" class="rec-reason">{{ t.reason }}</div>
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
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

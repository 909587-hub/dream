<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useStepJob } from '../composables/useStepJob'
import { useProjectsStore } from '../stores/projects'
import { useUiStore } from '../stores/ui'
import { articleSectionHtml, mdToHtml } from '../utils/markdown'
import type { Project } from '../types/project'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ go: [step: 'illustrate'] }>()
const projects = useProjectsStore()
const ui = useUiStore()
const { job, runStep } = useStepJob()

const review = computed(() => props.project.review)
const editorial = computed(() => props.project.article?.editorial)
const judge = computed(() => review.value?.judge ?? null)

const editing = ref(false)
const saving = ref(false)
const draft = ref<{ id: string; markdown: string }[]>([])
const introDraft = ref('')

const hasDownstream = computed(() => {
  const p = props.project
  return Boolean(p.illustrations || p.layout || p.cover || p.review)
})

watch(
  () => props.project.id,
  () => {
    editing.value = false
    draft.value = []
  },
)

// 正文被重新生成（或刚保存完）时退出编辑态
watch(
  () => props.project.article?.markdown,
  () => {
    if (editing.value) {
      editing.value = false
      draft.value = []
    }
  },
)

function startEdit(): void {
  const article = props.project.article
  if (!article || job.busyFor(props.project.id)) return
  introDraft.value = article.intro ?? ''
  draft.value = article.sections.map((s) => ({ id: s.id, markdown: s.markdown }))
  editing.value = true
}

function cancelEdit(): void {
  editing.value = false
  draft.value = []
}

async function saveEdit(): Promise<void> {
  if (saving.value) return
  if (draft.value.some((s) => !s.markdown.trim())) {
    ui.notify('章节内容不能为空', true)
    return
  }
  const invalidated = hasDownstream.value
  saving.value = true
  try {
    await projects.saveArticle(
      draft.value.map((s) => ({ id: s.id, markdown: s.markdown })),
      introDraft.value,
    )
    editing.value = false
    draft.value = []
    ui.notify(
      invalidated
        ? '正文已保存；基于旧正文的配图 / 排版 / 封面 / 评审已清空，需要重新生成'
        : '正文已保存',
    )
  } catch (e) {
    ui.notify(e instanceof Error ? e.message : String(e), true)
  } finally {
    saving.value = false
  }
}

async function generate(): Promise<void> {
  if (job.busyFor(props.project.id)) return
  await runStep('content')
}

async function runReview(): Promise<void> {
  if (job.busyFor(props.project.id)) return
  await runStep('review')
}

</script>

<template>
  <aside class="card step-actions" aria-label="正文操作栏">
    <h3>正文</h3>
    <p class="desc">
      3000 字以内整篇写作，长文分节起草。自动审读全文，必要时最多修订两轮，会增加模型用量。
    </p>
    <div v-if="editing" class="acts">
      <button class="btn primary" data-testid="save-article" :disabled="saving" @click="saveEdit">
        {{ saving ? '正在保存…' : '保存正文' }}
      </button>
      <button class="btn" data-testid="cancel-article" :disabled="saving" @click="cancelEdit">放弃修改</button>
    </div>
    <div v-else class="acts">
      <button
        :class="['btn', { primary: !project.article }]"
        data-testid="run-content"
        :disabled="job.busyFor(project.id) || editing"
        @click="generate"
      >
        {{ project.article ? '重新生成正文' : '生成正文' }}
      </button>
      <button
        v-if="project.article"
        class="btn primary"
        data-testid="next-illustrate"
        @click="emit('go', 'illustrate')"
      >
        下一步：找配图 →
      </button>
      <button
        v-if="project.article && !editing"
        class="btn"
        data-testid="edit-article"
        :disabled="job.busyFor(project.id)"
        @click="startEdit"
      >
        编辑正文
      </button>
      <button v-if="project.article"
        class="btn sm"
        data-testid="run-review"
        :disabled="job.busyFor(project.id) || editing"
        @click="runReview"
      >
        {{ review ? '重新评审' : '评审打分（参考）' }}
      </button>
    </div>

  </aside>
  <div v-if="editorial && !editing" class="card">
    <h3>自动校审 · {{ editorial.passed ? '通过' : '需复核' }}{{ editorial.score == null ? '' : ` · ${editorial.score}/100` }}</h3>
    <p class="desc">成稿 {{ project.article?.words }} 字，目标 {{ editorial.target }} 字 · 当前版本修订 {{ editorial.rounds }} 轮。评分仅基于提供的资料。</p>
    <p v-if="editorial.critical" class="note warn">可能存在偏题、事实或引用错误，请人工核对后再发布。</p>
    <ul class="facts"><li v-for="(issue, index) in editorial.issues" :key="index">{{ issue }}</li></ul>
  </div>
  <div v-if="project.article && review" class="card" data-testid="review-card">
    <h3>评审（参考）</h3>
    <template v-if="review">
      <template v-if="judge">
        <div class="rv-head">
          <span class="rv-score" data-testid="review-score">{{ judge.overall }}</span>
          <span class="rv-total">/ 5</span>
          <span v-if="review.model" class="rv-model" data-testid="review-model">
            {{ review.model.provider }} / {{ review.model.model }}
          </span>
        </div>
        <p v-if="judge.summary" class="desc" style="margin: 6px 0 0" data-testid="review-summary">
          {{ judge.summary }}
        </p>
        <div v-if="judge.dimensions.length" class="rv-dims" data-testid="review-dimensions">
          <div
            v-for="d in judge.dimensions"
            :key="d.key || d.label"
            class="rv-dim"
            data-testid="review-dimension"
          >
            <span class="rv-lbl">{{ d.label }}</span>
            <span class="rv-bar"><i :style="{ width: `${d.score * 20}%` }"></i></span>
            <b>{{ d.score }}/5</b>
            <span v-if="d.reason" class="rv-reason">{{ d.reason }}</span>
          </div>
        </div>
        <template v-if="judge.strengths.length">
          <label style="margin-top: 14px">写得好的地方</label>
          <ul class="facts" data-testid="review-strengths">
            <li v-for="(x, i) in judge.strengths" :key="i">{{ x }}</li>
          </ul>
        </template>
        <template v-if="judge.issues.length">
          <label style="margin-top: 14px">问题与修改建议</label>
          <div class="rv-issues" data-testid="review-issues">
            <div v-for="(x, i) in judge.issues" :key="i" class="rv-issue">
              <div v-if="x.quote" class="rv-quote">「{{ x.quote }}」</div>
              <div v-if="x.problem">{{ x.problem }}</div>
              <div v-if="x.suggestion" class="rv-sug">建议：{{ x.suggestion }}</div>
            </div>
          </div>
        </template>
      </template>
      <div v-else-if="review.judgeError" class="note warn" data-testid="review-judge-error">
        评审模型未出分：{{ review.judgeError }}
      </div>

      <template v-if="review.rules.items.length">
        <label style="margin-top: 14px" data-testid="review-rules-title">
          规则检查（{{ review.rules.warns }} 项提醒）
        </label>
        <div class="rv-rules" data-testid="review-rules">
          <div
            v-for="it in review.rules.items"
            :key="it.key"
            :class="['rv-rule', it.level]"
            :data-testid="`review-rule-${it.key}`"
          >
            <span class="rv-ic">{{ it.level === 'ok' ? '✓' : '!' }}</span>
            <div>
              <div class="rv-rt">{{ it.label }}{{ it.count ? `（${it.count}）` : '' }}</div>
              <div v-if="it.detail" class="rv-rd">{{ it.detail }}</div>
              <ul v-if="it.examples.length" class="rv-ex">
                <li v-for="(e, i) in it.examples" :key="i">{{ e }}</li>
              </ul>
            </div>
          </div>
        </div>
      </template>

      <div class="hint" style="margin-top: 10px" data-testid="review-note">
        {{ review.note || '仅供参考' }}
      </div>
    </template>
  </div>

  <template v-if="project.article">
    <template v-if="editing">
      <div v-if="hasDownstream" class="note warn" data-testid="article-edit-warn">
        保存后，基于旧正文的配图、排版、封面和评审会被清空，需要重新生成。
      </div>
      <div class="card" data-testid="article-editor">
        <h3>编辑正文</h3>
        <p class="desc">
          直接修改各节 Markdown（标题以每节第一行的「## 标题」为准），文中的 [n] 引用标注请保留。
        </p>
        <div class="article-edit-sec">
          <label for="article-intro">前言（不编号）</label>
          <textarea id="article-intro" v-model="introDraft" rows="5" placeholder="直接写开场段落，无需标题"></textarea>
        </div>
        <div v-for="(d, i) in draft" :key="d.id" class="article-edit-sec">
          <label>第 {{ i + 1 }} 节</label>
          <textarea
            v-model="d.markdown"
            rows="12"
            spellcheck="false"
            data-testid="article-textarea"
            :data-section-id="d.id"
          ></textarea>
        </div>
      </div>
    </template>
    <template v-else>
      <div v-if="project.article.intro" class="card">
        <div class="article" v-html="mdToHtml(project.article.intro)"></div>
      </div>
      <div
        v-for="s in project.article.sections"
        :key="s.id"
        class="card"
        data-testid="article-section"
      >
        <div class="article" v-html="articleSectionHtml(s.markdown, s.words)"></div>
      </div>
    </template>
  </template>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useStepJob } from '../composables/useStepJob'
import { useUiStore } from '../stores/ui'
import { articleSectionHtml } from '../utils/markdown'
import type { Project } from '../types/project'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ go: [step: 'illustrate'] }>()
const ui = useUiStore()
const { job, runStep } = useStepJob()

const review = computed(() => props.project.review)
const judge = computed(() => review.value?.judge ?? null)

async function generate(): Promise<void> {
  if (job.busy) return
  await runStep('content')
}

async function runReview(): Promise<void> {
  if (job.busy) return
  await runStep('review')
}

async function copyMarkdown(): Promise<void> {
  if (!props.project.article) return
  try {
    await navigator.clipboard.writeText(props.project.article.markdown)
    ui.notify('正文 Markdown 已复制')
  } catch {
    ui.notify('复制失败，请手动选择文本复制', true)
  }
}
</script>

<template>
  <div class="card">
    <h3>正文</h3>
    <p class="desc">
      逐节撰写，每节都能看到完整大纲和上一节结尾，保证衔接自然。用到的数据会带 [n] 标注资料来源。
    </p>
    <div class="acts">
      <button
        :class="['btn', { primary: !project.article }]"
        data-testid="run-content"
        :disabled="job.busy"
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
      <button v-if="project.article" class="btn" @click="copyMarkdown">复制 Markdown</button>
    </div>
  </div>

  <div v-if="project.article" class="card" data-testid="review-card">
    <h3>评审（参考）</h3>
    <p class="desc">
      规则检查是确定性的；打分由独立评审模型给出，只用来横向比较提示词效果，不作权威结论。
    </p>
    <div class="acts" style="margin-top: 10px">
      <button class="btn sm" data-testid="run-review" :disabled="job.busy" @click="runReview">
        {{ review ? '重新评审' : '评审打分（参考）' }}
      </button>
    </div>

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

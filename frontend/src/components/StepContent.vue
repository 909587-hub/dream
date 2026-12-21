<script setup lang="ts">
import { useStepJob } from '../composables/useStepJob'
import { useUiStore } from '../stores/ui'
import { articleSectionHtml } from '../utils/markdown'
import type { Project } from '../types/project'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ go: [step: 'illustrate'] }>()
const ui = useUiStore()
const { job, runStep } = useStepJob()

async function generate(): Promise<void> {
  if (job.busy) return
  await runStep('content')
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

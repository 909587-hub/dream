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


const editing = ref(false)
const saving = ref(false)
const draft = ref<{ id: string; markdown: string }[]>([])
const introDraft = ref('')

const hasDownstream = computed(() => {
  const p = props.project
  return Boolean(p.illustrations || p.layout || p.cover)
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
        ? '正文已保存；基于旧正文的配图 / 排版 / 封面已清空，需要重新生成'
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

</script>

<template>
  <aside class="card step-actions" aria-label="正文操作栏">
    <h3>正文</h3>
    <p class="desc">
      3000 字以内整篇写作，长文分节起草。生成后直接返回正文，不自动审读或修订。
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
    </div>

  </aside>
  <template v-if="project.article">
    <template v-if="editing">
      <div v-if="hasDownstream" class="note warn" data-testid="article-edit-warn">
        保存后，基于旧正文的配图、排版、封面会被清空，需要重新生成。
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

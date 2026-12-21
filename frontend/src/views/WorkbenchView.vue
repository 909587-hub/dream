<script setup lang="ts">
import { computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ProgressBox from '../components/ProgressBox.vue'
import StepContent from '../components/StepContent.vue'
import StepCover from '../components/StepCover.vue'
import StepIllustrate from '../components/StepIllustrate.vue'
import StepLayout from '../components/StepLayout.vue'
import StepOutline from '../components/StepOutline.vue'
import StepResearch from '../components/StepResearch.vue'
import StepTabs from '../components/StepTabs.vue'
import { exportHtmlUrl, exportMarkdownUrl, previewUrl } from '../api/projects'
import { useProjectsStore } from '../stores/projects'
import { useUiStore } from '../stores/ui'
import type { StepKey } from '../types/project'
import {
  STEPS,
  firstUnfinishedIndex,
  isStepKey,
  stepIndexByKey,
  stepUnlocked,
} from '../utils/steps'

const route = useRoute()
const router = useRouter()
const projects = useProjectsStore()
const ui = useUiStore()

const projectId = computed(() => String(route.params.id || ''))
const project = computed(() =>
  projects.current?.id === projectId.value ? projects.current : null,
)

const currentIndex = computed(() => {
  const p = project.value
  if (!p) return 0
  const q = route.query.step
  let idx = isStepKey(q) ? stepIndexByKey(q) : firstUnfinishedIndex(p)
  if (!stepUnlocked(p, idx)) idx = firstUnfinishedIndex(p)
  return Math.max(0, idx)
})

const currentStep = computed<StepKey>(() => STEPS[currentIndex.value]?.key ?? 'research')

const title = computed(() => project.value?.outline?.title || project.value?.topic || '')

const sub = computed(() => {
  const p = project.value
  if (!p) return ''
  const parts = [
    p.outline?.title ? `选题：${p.topic}` : '',
    p.article ? `${p.article.words} 字` : '',
    p.illustrations
      ? `${p.illustrations.sections.filter((s) => s.chosenId).length} 张配图`
      : '',
  ].filter(Boolean)
  return parts.join(' · ') || '尚未开始'
})

watch(
  projectId,
  async (id) => {
    if (!id) return
    try {
      await projects.load(id)
    } catch (e) {
      ui.notify(e instanceof Error ? e.message : String(e), true)
      await router.replace('/')
    }
  },
  { immediate: true },
)

function selectTab(index: number): void {
  const key = STEPS[index]?.key
  if (!key) return
  goStep(key)
}

function goStep(key: StepKey): void {
  void router.replace({ query: { ...route.query, step: key } })
}

async function remove(): Promise<void> {
  const p = project.value
  if (!p) return
  const name = p.outline?.title || p.topic
  if (!window.confirm(`确定删除「${name}」？该项目的所有产物都会丢失。`)) return
  try {
    await projects.remove(p.id)
    await router.push('/')
    ui.notify('已删除')
  } catch (e) {
    ui.notify(e instanceof Error ? e.message : String(e), true)
  }
}
</script>

<template>
  <div v-if="project" class="workbench" data-testid="workbench">
    <header class="topbar">
      <div class="topic">
        <h2 data-testid="workbench-title">{{ title }}</h2>
        <div class="sub">{{ sub }}</div>
      </div>
      <div class="topacts">
        <a
          class="btn"
          :class="{ off: !project.layout }"
          data-testid="link-preview"
          :href="project.layout ? previewUrl(project.id) : undefined"
          target="_blank"
          rel="noreferrer"
          >预览</a
        >
        <a
          class="btn"
          :class="{ off: !project.layout }"
          data-testid="link-export-md"
          :href="project.layout ? exportMarkdownUrl(project.id) : undefined"
          >导出 MD</a
        >
        <a
          class="btn"
          :class="{ off: !project.layout }"
          data-testid="link-export-html"
          :href="project.layout ? exportHtmlUrl(project.id) : undefined"
          >导出 HTML</a
        >
        <button class="btn danger" data-testid="delete-project" @click="remove">删除</button>
      </div>
    </header>

    <StepTabs :project="project" :current="currentIndex" @select="selectTab" />

    <div class="panel">
      <ProgressBox />
      <StepResearch
        v-if="currentStep === 'research'"
        :project="project"
        @go="goStep"
      />
      <StepOutline v-else-if="currentStep === 'outline'" :project="project" @go="goStep" />
      <StepContent v-else-if="currentStep === 'content'" :project="project" @go="goStep" />
      <StepIllustrate
        v-else-if="currentStep === 'illustrate'"
        :project="project"
        @go="goStep"
      />
      <StepLayout v-else-if="currentStep === 'layout'" :project="project" @go="goStep" />
      <StepCover v-else-if="currentStep === 'cover'" :project="project" @go="goStep" />
    </div>
  </div>
  <div v-else class="empty" data-testid="workbench-loading">
    <p>正在加载项目…</p>
  </div>
</template>

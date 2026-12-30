<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ProgressBox from '../components/ProgressBox.vue'
import SkillPanel from '../components/SkillPanel.vue'
import StepContent from '../components/StepContent.vue'
import StepCover from '../components/StepCover.vue'
import StepIllustrate from '../components/StepIllustrate.vue'
import StepLayout from '../components/StepLayout.vue'
import StepOutline from '../components/StepOutline.vue'
import StepResearch from '../components/StepResearch.vue'
import StepTabs from '../components/StepTabs.vue'
import StepTopic from '../components/StepTopic.vue'
import { exportHtmlUrl, exportMarkdownUrl, previewUrl } from '../api/projects'
import { useStepJob } from '../composables/useStepJob'
import { useProjectsStore } from '../stores/projects'
import { useUiStore } from '../stores/ui'
import type { StepKey } from '../types/project'
import {
  STEPS,
  stepDone,
  firstUnfinishedIndex,
  isStepKey,
  stepIndexByKey,
  stepUnlocked,
} from '../utils/steps'

const route = useRoute()
const router = useRouter()
const projects = useProjectsStore()
const ui = useUiStore()
const { resumeStep } = useStepJob()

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

watch([projectId, currentStep], () => {
  window.scrollTo({ top: 0, behavior: 'instant' })
  const active = document.querySelector<HTMLElement>('.step[aria-current="step"]')
  active?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
}, { flush: 'post' })

const squash = (s: string): string => s.replace(/\s+/g, ' ').trim()

const title = computed(() =>
  squash(project.value?.outline?.title || project.value?.topic || ''),
)

const sub = computed(() => {
  const p = project.value
  if (!p) return ''
  const parts = [
    p.outline?.title ? `选题：${squash(p.topic)}` : '',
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
      // 刷新页面时如果该项目的任务还在跑，重新接上进度（loading / 取消按钮）
      void resumeStep(id)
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

const copying = ref(false)

async function copyRich(html: string, text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && typeof ClipboardItem !== 'undefined') {
      await navigator.clipboard.write([
        new ClipboardItem({
          'text/html': new Blob([html], { type: 'text/html' }),
          'text/plain': new Blob([text], { type: 'text/plain' }),
        }),
      ])
      return true
    }
  } catch {
    // 退回到 execCommand 复制
  }
  const holder = document.createElement('div')
  holder.contentEditable = 'true'
  holder.style.position = 'fixed'
  holder.style.left = '-9999px'
  holder.style.top = '0'
  holder.innerHTML = html
  document.body.appendChild(holder)
  const range = document.createRange()
  range.selectNodeContents(holder)
  const selection = window.getSelection()
  selection?.removeAllRanges()
  selection?.addRange(range)
  let ok = false
  try {
    ok = document.execCommand('copy')
  } catch {
    ok = false
  }
  selection?.removeAllRanges()
  holder.remove()
  return ok
}

async function copyWechat(): Promise<void> {
  const p = project.value
  if (!p?.layout || copying.value) return
  copying.value = true
  try {
    const res = await fetch(exportHtmlUrl(p.id))
    if (!res.ok) throw new Error('复制失败，请先完成排版')
    const html = await res.text()
    const doc = new DOMParser().parseFromString(html, 'text/html')
    const fragment = doc.body.innerHTML
    const plain = doc.body.textContent || ''
    const ok = await copyRich(fragment, plain)
    ui.notify(
      ok ? '已复制，可直接粘贴到公众号编辑器' : '复制失败，请打开导出 HTML 后手动全选复制',
      !ok,
    )
  } catch (e) {
    ui.notify(e instanceof Error ? e.message : String(e), true)
  } finally {
    copying.value = false
  }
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
    <div class="wb-head">
      <header class="topbar">
        <div class="topic">
          <h2 data-testid="workbench-title" :title="title">{{ title }}</h2>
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
          <button
            class="btn"
            :class="{ off: !project.layout }"
            data-testid="copy-wechat"
            :disabled="!project.layout || copying"
            @click="copyWechat"
          >
            {{ copying ? '复制中…' : '复制到公众号' }}
          </button>
          <a
            class="btn"
            :class="{ off: !project.layout }"
            data-testid="link-export-html"
            :href="project.layout ? exportHtmlUrl(project.id) : undefined"
            >导出 HTML</a
          >
          <span class="sep"></span>
          <button class="btn danger" data-testid="delete-project" @click="remove">删除</button>
        </div>
      </header>

      <StepTabs :project="project" :current="currentIndex" @select="selectTab" />
    </div>

    <div class="panel step-workspace">
      <ProgressBox :project-id="project.id" />
      <SkillPanel :project="project" :step="currentStep" />
      <StepTopic v-if="currentStep === 'topic'" :key="project.id" :project="project" @go="goStep" />
      <StepResearch
        v-else-if="currentStep === 'research'"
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
      <section v-if="!['topic', 'research', 'illustrate'].includes(currentStep) && !stepDone(project, currentIndex)" class="card step-context">
        <h3>{{ project.outline?.title || project.topic }}</h3>
        <p v-if="project.article?.intro">{{ project.article.intro }}</p>
        <ol v-if="project.outline?.sections.length">
          <li v-for="section in project.outline.sections" :key="section.id">
            <b>{{ section.heading }}</b>
            <p v-if="section.summary">{{ section.summary }}</p>
          </li>
        </ol>
        <p v-else-if="project.research?.digest?.summary">{{ project.research.digest.summary }}</p>
        <p v-else>{{ project.notes || '确认选题和写作要求后，开始搜集资料。' }}</p>
      </section>
    </div>
  </div>
  <div v-else class="empty" data-testid="workbench-loading">
    <p>正在加载项目…</p>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { apiSend } from '../api/client'
import { defaultAuthor } from '../utils/authors'
import { useStepJob } from '../composables/useStepJob'
import { useProjectsStore } from '../stores/projects'
import { useSkillStore } from '../stores/skill'
import { useUiStore } from '../stores/ui'
import type { Project } from '../types/project'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ go: [step: 'research'] }>()
const projects = useProjectsStore()
const skillStore = useSkillStore()
const ui = useUiStore()
const { job } = useStepJob()

const topic = ref(props.project.topic)
const notes = ref(props.project.notes || '')
const words = ref(props.project.requirements.words)

const research = computed(() => props.project.research)
const fields = {
  theme: '搜集主题与范围', question: '想通过资料弄清的核心问题', avoid: '资料搜集要避开的方向',
}
const brief = ref<Record<string, string>>({})
const saving = ref(false)
const planning = ref(false)
const preview = ref(false)
/** 只保留精简后的搜集方向字段，避免旧项目残留字段被提交 */
function pickBrief(source?: Record<string, string>): Record<string, string> {
  return Object.fromEntries(
    Object.keys(fields).map((key) => [key, source?.[key] ?? '']),
  )
}
watch(() => [props.project.id, research.value?.brief] as const, () => {
  brief.value = pickBrief(props.project.requirements.brief ?? research.value?.brief)
  preview.value = false
}, { immediate: true })
watch([topic, notes], () => {
  preview.value = false
  skillStore.setDraft(props.project.id, 'topic', { topic: topic.value, notes: notes.value })
}, { immediate: true })

async function plan(): Promise<void> {
  const id = props.project.id
  planning.value = true
  try {
    const result = await apiSend<{ brief: Record<string, string> }>(
      `/projects/${encodeURIComponent(id)}/brief/preview`, 'POST', { topic: topic.value, notes: notes.value },
    )
    if (id !== props.project.id) return
    brief.value = pickBrief(result.brief)
    preview.value = true
  } catch (error) {
    ui.notify(error instanceof Error ? error.message : String(error), true)
  } finally {
    planning.value = false
  }
}
async function start(): Promise<void> {
  if (job.busyFor(props.project.id)) return
  const t = topic.value.trim() || props.project.topic
  const confirmed = pickBrief(brief.value)
  if (!confirmed.theme?.trim()) return ui.notify('请填写搜集主题', true)
  saving.value = true
  const requirements = {
    ...props.project.requirements,
    brief: confirmed,
    words: Number(words.value) || props.project.requirements.words,
    author: defaultAuthor(),
  }
  try {
    await projects.updateMeta(props.project.id, { topic: t, notes: notes.value, requirements })
  } catch (e) {
    ui.notify(e instanceof Error ? e.message : String(e), true)
    return
  } finally {
    saving.value = false
  }
  emit('go', 'research')
}
</script>

<template>
  <aside class="card step-actions" aria-label="选题操作栏">
    <h3>确定选题</h3>
    <p class="desc">
      可手动填写搜集方向，或让模型分析。它只指导资料搜集，不影响后续大纲与正文的写法。确认后仅保存选题，不启动搜索。
    </p>
    <label>选题</label>
    <textarea v-model="topic" :disabled="planning" data-testid="research-topic" rows="2"></textarea>
    <label>补充要求</label>
    <textarea
      v-model="notes"
      :disabled="planning"
      data-testid="research-notes"
      rows="2"
      placeholder="想强调的角度、必须覆盖的内容…"
    ></textarea>
    <div class="row">
      <div>
        <label>目标字数</label>
        <input v-model.number="words" data-testid="research-words" type="number" :min="500" step="100" />
      </div>
    </div>
    <div class="acts">
      <button class="btn" :class="{ primary: !preview }" :disabled="planning || saving || job.busyFor(project.id)" @click="plan">
        {{ planning ? '正在分析…' : research || preview ? '重新分析搜集方向' : '分析搜集方向' }}
      </button>
      <button class="btn primary" data-testid="confirm-topic" :disabled="planning || saving || job.busyFor(project.id) || !topic.trim() || !brief.theme?.trim()" @click="start">
        {{ saving ? '保存中…' : '确认选题，进入资料搜集 →' }}
      </button>
    </div>
  </aside>
  <div class="card">
    <h3>搜集方向</h3>
    <p class="desc">只用于指导资料搜集，不预设文章结构、论点或写法。搜集主题必填，其余可按需补充。</p>
    <label v-for="(label, key) in fields" :key="key">{{ label }}
      <textarea v-model="brief[key]" maxlength="800" rows="2" :disabled="planning || saving || job.busyFor(project.id)"></textarea>
    </label>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { listSkillRuns, previewSkill } from '../api/skills'
import SkillSnapshotView from './SkillSnapshotView.vue'
import { useJobStore } from '../stores/job'
import { useSkillStore } from '../stores/skill'
import { defaultAuthor } from '../utils/authors'
import type { Project, SkillPreview, SkillRun, StepKey } from '../types/project'

const AUTHOR_SKILLS: ReadonlySet<string> = new Set(['research', 'outline', 'content'])

const SKILLS_BY_STEP: Record<StepKey, string[]> = {
  topic: ['topic'],
  research: ['research'],
  outline: ['outline'],
  content: ['content'],
  illustrate: ['illustrate'],
  layout: ['layout'],
  cover: ['cover'],
}

const SKILL_NAMES: Record<string, string> = {
  topic: '规划创作方向',
  research: '搜集资料',
  outline: '生成大纲',
  content: '生成正文',
  illustrate: '配图',
  layout: '排版合成',
  cover: '生成封面',
}

const RUN_STATUS: Record<SkillRun['status'], { label: string; cls: string }> = {
  queued: { label: '排队中', cls: 'warn' },
  running: { label: '运行中', cls: 'warn' },
  succeeded: { label: '成功', cls: 'ok' },
  failed: { label: '失败', cls: 'warn' },
  canceled: { label: '已取消', cls: '' },
}

const props = defineProps<{ project: Project; step: StepKey }>()
const skillStore = useSkillStore()
const jobStore = useJobStore()

const skillKeys = computed(() => SKILLS_BY_STEP[props.step] ?? [props.step])
const activeKey = ref(skillKeys.value[0] ?? props.step)
const open = ref(false)
const tab = ref<'preview' | 'history'>('preview')
const loading = ref(false)
const error = ref('')
const preview = ref<SkillPreview | null>(null)
const runs = ref<SkillRun[]>([])
const runsError = ref('')

let seq = 0
let runsSeq = 0
let timer: ReturnType<typeof setTimeout> | null = null

watch(
  skillKeys,
  (keys) => {
    if (!keys.includes(activeKey.value)) activeKey.value = keys[0] ?? props.step
  },
  { immediate: true },
)

watch([() => props.project.id, activeKey], () => {
  preview.value = null
  runs.value = []
  error.value = ''
  runsError.value = ''
  tab.value = 'preview'
  open.value = false
})

const params = computed(() => skillStore.draftFor(props.project.id, activeKey.value))
const lastRun = computed(() => runs.value[0] ?? null)
const inputNames = computed(() => {
  const labels = (preview.value?.inputs ?? []).map((item) => item.label)
  if (!labels.length) return ''
  return labels.length > 4
    ? `${labels.slice(0, 4).join('、')} 等 ${labels.length} 项`
    : labels.join('、')
})

async function load(): Promise<void> {
  const id = ++seq
  loading.value = true
  error.value = ''
  try {
    const previewParams = AUTHOR_SKILLS.has(activeKey.value)
      ? { ...params.value, author: defaultAuthor() }
      : params.value
    const data = await previewSkill(props.project.id, activeKey.value, previewParams)
    if (id !== seq) return
    preview.value = data
  } catch (e) {
    if (id !== seq) return
    error.value = e instanceof Error ? e.message : String(e)
    open.value = true
    tab.value = 'preview'
  } finally {
    if (id === seq) loading.value = false
  }
}

async function loadRuns(): Promise<void> {
  const id = ++runsSeq
  runsError.value = ''
  try {
    const data = await listSkillRuns(props.project.id, activeKey.value, 5)
    if (id !== runsSeq) return
    runs.value = data.runs
  } catch (e) {
    if (id !== runsSeq) return
    runsError.value = e instanceof Error ? e.message : String(e)
  }
}

function schedule(): void {
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => {
    timer = null
    void load()
    void loadRuns()
  }, 150)
}

watch(
  [
    () => props.project.id,
    activeKey,
    () => props.project.updatedAt,
    () => jobStore.busyFor(props.project.id),
    () => skillStore.drafts,
    params,
  ],
  schedule,
  { immediate: true, deep: true },
)

onBeforeUnmount(() => {
  if (timer) clearTimeout(timer)
})

function pickSkill(key: string): void {
  activeKey.value = key
}

function runStatusLabel(status: SkillRun['status']): string {
  return RUN_STATUS[status]?.label || status
}

function runStatusClass(status: SkillRun['status']): string {
  return RUN_STATUS[status]?.cls || ''
}

function formatTime(value: string | null): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', { hour12: false })
}
</script>

<template>
  <section class="card skill-panel" data-testid="skill-panel">
    <header class="skill-head">
      <div class="skill-title">
        <div class="skill-title-row">
          <h3>
            <span data-testid="skill-name">{{ preview?.skill.name || SKILL_NAMES[activeKey] || activeKey }}</span>
            <span v-if="preview" class="skill-version">v{{ preview.skill.version }}</span>
          </h3>
          <span class="skill-kicker">提交检查</span>
          <span
            v-if="preview"
            class="skill-badge"
            :class="preview.ready ? 'ok' : 'warn'"
            data-testid="skill-ready"
          >{{ preview.ready ? '就绪' : '暂不可提交' }}</span>
          <span
            v-if="preview?.warnings.length"
            class="skill-badge warn"
            data-testid="skill-warning-count"
          >{{ preview.warnings.length }} 条提醒</span>
          <span
            v-if="lastRun"
            class="skill-badge"
            :class="runStatusClass(lastRun.status)"
            :title="formatTime(lastRun.finishedAt || lastRun.startedAt || lastRun.createdAt)"
            data-testid="skill-last-run"
          >上次：{{ runStatusLabel(lastRun.status) }}<template v-if="lastRun.artifactVersion"> · 产物 v{{ lastRun.artifactVersion }}</template></span>
        </div>
        <p class="desc skill-desc">{{ preview?.skill.description || '正在读取本步的输入、模型与提示词…' }}</p>
        <p v-if="preview" class="skill-summary" data-testid="skill-summary">
          <span>读取 {{ preview.inputs.length }} 项输入</span>
          <span class="skill-dot">·</span>
          <span>{{ preview.calls.length }} 次模型 / 搜索</span>
          <span class="skill-dot">·</span>
          <span>产出 {{ preview.outputs.length }} 项</span>
          <span v-if="inputNames" class="skill-summary-names">输入：{{ inputNames }}</span>
        </p>
      </div>
      <button
        class="skill-toggle"
        type="button"
        :aria-expanded="open"
        data-testid="skill-toggle"
        @click="open = !open"
      >
        <span>{{ open ? '收起' : '查看详情' }}</span>
        <span class="skill-chev" :class="{ open }" aria-hidden="true">▾</span>
      </button>
    </header>

    <div v-if="skillKeys.length > 1" class="skill-tabs" role="tablist" aria-label="本步 Skill">
      <button
        v-for="key in skillKeys"
        :key="key"
        type="button"
        class="skill-tab"
        :class="{ on: key === activeKey }"
        role="tab"
        :aria-selected="key === activeKey"
        :data-testid="`skill-tab-${key}`"
        @click="pickSkill(key)"
      >
        {{ SKILL_NAMES[key] || key }}
      </button>
    </div>

    <div v-if="open" class="skill-body">
      <div class="skill-subtabs" role="tablist" aria-label="检查内容">
        <button
          type="button"
          class="skill-subtab"
          :class="{ on: tab === 'preview' }"
          role="tab"
          :aria-selected="tab === 'preview'"
          data-testid="skill-view-preview"
          @click="tab = 'preview'"
        >
          本次将提交
        </button>
        <button
          type="button"
          class="skill-subtab"
          :class="{ on: tab === 'history' }"
          role="tab"
          :aria-selected="tab === 'history'"
          data-testid="skill-view-history"
          @click="tab = 'history'"
        >
          上次实际提交
          <span v-if="runs.length" class="skill-count">{{ runs.length }}</span>
        </button>
      </div>

      <section v-if="tab === 'preview'" class="skill-pane" data-testid="skill-preview">
        <p v-if="error" class="note err" data-testid="skill-error">{{ error }}</p>
        <SkillSnapshotView v-else-if="preview" :snapshot="preview" />
        <p v-else-if="loading" class="desc">正在生成提交预览…</p>
      </section>

      <section v-else class="skill-pane" data-testid="skill-history">
        <p v-if="runsError" class="note err" data-testid="skill-runs-error">{{ runsError }}</p>
        <p v-else-if="!runs.length" class="desc" data-testid="skill-runs-empty">
          本步还没运行过；运行后这里会出现实际提交记录。
        </p>
        <details
          v-for="run in runs"
          :key="run.id"
          class="skill-run"
          :data-testid="`skill-run-${run.jobId}`"
        >
          <summary>
            <span class="skill-badge" :class="runStatusClass(run.status)">
              {{ runStatusLabel(run.status) }}
            </span>
            <b>{{ formatTime(run.finishedAt || run.startedAt || run.createdAt) }}</b>
            <span class="skill-source">Job {{ run.jobId }} · Skill v{{ run.skillVersion }}</span>
            <span v-if="run.artifactVersion" class="tag">产物 v{{ run.artifactVersion }}</span>
            <span v-if="run.error" class="tag warn">{{ run.error }}</span>
          </summary>
          <p v-if="run.error" class="note err">{{ run.error }}</p>
          <SkillSnapshotView v-if="run.snapshot?.skill" :snapshot="run.snapshot" />
        </details>
      </section>
    </div>
  </section>
</template>

<style scoped>
.skill-panel {
  border-color: color-mix(in srgb, var(--ac) 22%, var(--line));
  background: color-mix(in srgb, var(--ac) 2.5%, var(--panel));
  padding: 14px 18px;
}
.skill-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}
.skill-title {
  min-width: 0;
}
.skill-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.skill-title h3 {
  display: flex;
  align-items: baseline;
  gap: 7px;
  margin: 0;
  font-size: 15px;
  font-weight: 650;
}
.skill-desc {
  margin: 5px 0 0;
}
.skill-summary {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin: 7px 0 0;
  font-size: 12px;
  color: var(--sub);
}
.skill-dot {
  color: var(--faint);
}
.skill-summary-names {
  color: var(--faint);
  margin-left: 2px;
}
.skill-kicker {
  font-size: 11px;
  font-weight: 500;
  color: var(--faint);
  letter-spacing: 0.04em;
}
.skill-version {
  font: 12px var(--mono);
  color: var(--ac);
  background: var(--accent-light);
  border: 1px solid color-mix(in srgb, var(--ac) 22%, transparent);
  border-radius: 20px;
  padding: 1px 7px;
}
.skill-toggle {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex: none;
  border: 1px solid var(--line);
  background: var(--panel);
  color: var(--sub);
  border-radius: var(--r);
  padding: 5px 10px;
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}
.skill-toggle:hover {
  border-color: var(--ac);
  color: var(--ac);
}
.skill-chev {
  display: inline-block;
  transition: transform 0.15s ease;
}
.skill-chev.open {
  transform: rotate(180deg);
}
.skill-badge {
  font-size: 11.5px;
  padding: 3px 9px;
  border-radius: 20px;
  border: 1px solid var(--line);
  background: var(--bg);
  color: var(--sub);
  white-space: nowrap;
}
.skill-badge.ok {
  color: var(--ok);
  border-color: color-mix(in srgb, var(--ok) 30%, transparent);
  background: color-mix(in srgb, var(--ok) 8%, transparent);
}
.skill-badge.warn {
  color: var(--warn);
  border-color: color-mix(in srgb, var(--warn) 30%, transparent);
  background: color-mix(in srgb, var(--warn) 8%, transparent);
}
.skill-tabs,
.skill-subtabs {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-top: 12px;
  padding: 3px;
  border-radius: var(--r);
  background: var(--bg);
  border: 1px solid var(--line);
}
.skill-tab,
.skill-subtab {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  border: none;
  background: transparent;
  color: var(--sub);
  font: inherit;
  font-size: 12px;
  padding: 5px 11px;
  border-radius: var(--r-sm);
  cursor: pointer;
}
.skill-tab.on,
.skill-subtab.on {
  background: var(--panel);
  color: var(--ac);
  font-weight: 600;
  box-shadow: var(--shadow-sm);
}
.skill-count {
  font-size: 11px;
  font-weight: 600;
  color: var(--faint);
  background: var(--bg);
  border-radius: 20px;
  padding: 0 6px;
  line-height: 17px;
}
.skill-body {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px dashed var(--line);
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-height: min(68vh, 620px);
  overflow-y: auto;
  overscroll-behavior: contain;
}
.skill-pane {
  min-width: 0;
}
.skill-history {
  min-width: 0;
}
.skill-run {
  border: 1px solid var(--line);
  border-radius: var(--r);
  background: var(--panel);
  padding: 8px 10px;
  margin-bottom: 8px;
}
.skill-run > summary {
  cursor: pointer;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12.5px;
}
.skill-run > .skill-snapshot,
.skill-run > .note {
  margin-top: 10px;
}
.skill-source {
  font-size: 11.5px;
  color: var(--faint);
}
</style>

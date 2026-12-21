<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DegradedNote from './DegradedNote.vue'
import { useStepJob } from '../composables/useStepJob'
import { useProjectsStore } from '../stores/projects'
import { useUiStore } from '../stores/ui'
import type { Project } from '../types/project'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ go: [step: 'outline'] }>()
const projects = useProjectsStore()
const ui = useUiStore()
const { job, runStep } = useStepJob()

const topic = ref(props.project.topic)
const notes = ref(props.project.notes || '')
const words = ref(props.project.requirements.words)
const style = ref(props.project.requirements.style)

const research = computed(() => props.project.research)
const digest = computed(() => research.value?.digest ?? null)

watch(
  () => props.project.id,
  () => {
    topic.value = props.project.topic
    notes.value = props.project.notes || ''
    words.value = props.project.requirements.words
    style.value = props.project.requirements.style
  },
)

async function start(): Promise<void> {
  if (job.busy) return
  const t = topic.value.trim() || props.project.topic
  const requirements = {
    ...props.project.requirements,
    words: Number(words.value) || props.project.requirements.words,
    style: style.value || props.project.requirements.style,
  }
  try {
    await projects.updateMeta(props.project.id, { topic: t, notes: notes.value, requirements })
  } catch (e) {
    ui.notify(e instanceof Error ? e.message : String(e), true)
    return
  }
  const ok = await runStep('research')
  if (ok) emit('go', 'outline')
}
</script>

<template>
  <div class="card">
    <h3>选题与资料搜集</h3>
    <p class="desc">
      把选题拆成多个检索角度并发搜索，再归纳成结构化的写作资料包。资料编号会在正文里以 [n] 形式溯源。
    </p>
    <label>选题</label>
    <textarea v-model="topic" data-testid="research-topic" rows="2"></textarea>
    <label>补充要求</label>
    <textarea
      v-model="notes"
      data-testid="research-notes"
      rows="2"
      placeholder="想强调的角度、必须覆盖的内容…"
    ></textarea>
    <div class="row">
      <div>
        <label>目标字数</label>
        <input v-model.number="words" data-testid="research-words" type="number" :min="500" step="100" />
      </div>
      <div class="grow">
        <label>语言风格</label>
        <input v-model="style" />
      </div>
    </div>
    <div class="acts">
      <button class="btn primary" data-testid="run-research" :disabled="job.busy" @click="start">
        {{ project.research ? '重新搜集资料' : '开始搜集资料' }}
      </button>
      <button
        v-if="project.research"
        class="btn"
        data-testid="next-outline"
        @click="emit('go', 'outline')"
      >
        下一步：生成大纲 →
      </button>
    </div>
  </div>

  <template v-if="research">
    <DegradedNote :degraded="research.degraded" :note="research.note" />

    <template v-if="digest">
      <div v-if="digest.summary" class="card">
        <h3>资料概述</h3>
        <p class="desc" style="margin: 0" data-testid="digest-summary">{{ digest.summary }}</p>
        <div v-if="digest.angles.length" style="margin-top: 12px">
          <label style="margin-top: 0">建议切入角度</label>
          <div class="tags">
            <span v-for="(a, i) in digest.angles" :key="i" class="tag">{{ a }}</span>
          </div>
        </div>
      </div>

      <div v-if="digest.facts.length" class="card">
        <h3>关键事实（{{ digest.facts.length }}）</h3>
        <ul class="facts">
          <li v-for="(f, i) in digest.facts" :key="i">
            {{ f.point }} <span class="ref">[{{ f.sourceIndex ?? '?' }}]</span>
          </li>
        </ul>
      </div>

      <div v-if="digest.quotes.length" class="card">
        <h3>可用引述</h3>
        <ul class="facts">
          <li v-for="(q, i) in digest.quotes" :key="i">
            {{ q.speaker || '相关人士' }}：「{{ q.text }}」
            <span class="ref">[{{ q.sourceIndex ?? '?' }}]</span>
          </li>
        </ul>
      </div>

      <div v-if="digest.gaps.length" class="note warn">
        资料缺口：{{ digest.gaps.join('；') }}
      </div>
    </template>

    <div v-if="research.sources.length" class="card">
      <h3>资料来源（{{ research.sources.length }}）</h3>
      <p class="desc">检索角度：{{ research.angles.join('　/　') }}</p>
      <div class="srcs">
        <div
          v-for="(s, i) in research.sources"
          :key="i"
          class="src"
          data-testid="source-item"
        >
          <span class="idx">[{{ i }}]</span>
          <div>
            <div class="t">{{ s.title }}</div>
            <div v-if="s.snippet" class="s">{{ s.snippet }}</div>
            <div class="meta">
              <a :href="s.url" target="_blank" rel="noreferrer">{{ s.site || s.url }}</a>
              <template v-if="s.date"> · {{ s.date }}</template>
              <template v-if="s.angle"> · 角度：{{ s.angle }}</template>
            </div>
          </div>
        </div>
      </div>
    </div>
  </template>
</template>

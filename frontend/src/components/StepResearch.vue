<script setup lang="ts">
import { computed, watch } from 'vue'
import DegradedNote from './DegradedNote.vue'
import { useStepJob } from '../composables/useStepJob'
import { useSkillStore } from '../stores/skill'
import type { Project } from '../types/project'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ go: [step: 'topic' | 'outline'] }>()
const { job, runStep } = useStepJob()
const skillStore = useSkillStore()
const research = computed(() => props.project.research)
const digest = computed(() => research.value?.digest ?? null)
const brief = computed(() => props.project.requirements.brief ?? research.value?.brief)
const changed = computed(() => research.value && JSON.stringify(brief.value) !== JSON.stringify(research.value.brief))
const busy = computed(() => job.busyFor(props.project.id))

watch(
  brief,
  (b) => {
    skillStore.setDraft(props.project.id, 'research', b?.theme ? { brief: { ...b } } : {})
  },
  { immediate: true, deep: true },
)

async function start(): Promise<void> {
  if (busy.value) return
  if (props.project.outline && !window.confirm('重新搜集会清除原大纲、正文和后续成果，确定继续吗？')) return
  await runStep('research', brief.value?.theme ? { brief: brief.value } : {})
}
</script>

<template>
  <aside class="card step-actions" aria-label="资料操作栏">
    <h3>资料搜集</h3>
    <p class="desc">根据已确认的方向搜索事实、案例和反证。</p>
    <div class="acts">
      <button class="btn primary" data-testid="run-research" :disabled="busy" @click="start">{{ research ? '重新搜集资料' : '开始搜集资料' }}</button>
      <button class="btn" :disabled="busy" @click="emit('go', 'topic')">返回修改选题</button>
      <button v-if="research && !changed" class="btn" data-testid="next-outline" :disabled="busy" @click="emit('go', 'outline')">下一步：生成大纲 →</button>
    </div>
  </aside>
  <div class="card">
    <h3>{{ brief?.theme || project.topic }}</h3>
    <p v-if="brief?.question">{{ brief.question }}</p>
    <p v-if="brief?.thesis" class="desc">{{ brief.thesis }}</p>
    <p v-if="changed" class="note warn">创作方向已修改，下方仍是旧资料，请重新搜集。</p>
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
        资料缺口（仅内部参考，不会写进正文）：{{ digest.gaps.join('；') }}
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

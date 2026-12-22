<script setup lang="ts">
import { useJobStore } from '../stores/job'
import { STEPS, stepDone, stepUnlocked } from '../utils/steps'
import type { Project } from '../types/project'

const props = defineProps<{ project: Project | null; current: number }>()
const emit = defineEmits<{ select: [index: number] }>()
const job = useJobStore()

function click(i: number): void {
  if (props.project && job.busyFor(props.project.id)) return
  if (!stepUnlocked(props.project, i)) return
  emit('select', i)
}
</script>

<template>
  <nav class="steps" data-testid="step-tabs" aria-label="创作步骤">
    <button
      v-for="(s, i) in STEPS"
      :key="s.key"
      :aria-current="current === i ? 'step' : undefined"
      :aria-disabled="!stepUnlocked(project, i) || (!!project && job.busyFor(project.id))"
      :title="!stepUnlocked(project, i) ? `请先完成${STEPS[Math.min(i - 1, 3)]?.name}` : s.name"
      :class="[
        'step',
        { on: current === i, done: stepDone(project, i), lock: !stepUnlocked(project, i) },
      ]"
      :data-testid="`step-tab-${s.key}`"
      @click="click(i)"
    >
      <span class="n">{{ stepDone(project, i) && current !== i ? '✓' : String(i + 1) }}</span>
      {{ s.name }}
    </button>
  </nav>
</template>

<script setup lang="ts">
import { useJobStore } from '../stores/job'
import { STEPS, stepDone, stepUnlocked } from '../utils/steps'
import type { Project } from '../types/project'

const props = defineProps<{ project: Project | null; current: number }>()
const emit = defineEmits<{ select: [index: number] }>()
const job = useJobStore()

function click(i: number): void {
  if (job.busy) return
  if (!stepUnlocked(props.project, i)) return
  emit('select', i)
}
</script>

<template>
  <nav class="steps" data-testid="step-tabs">
    <div
      v-for="(s, i) in STEPS"
      :key="s.key"
      :class="[
        'step',
        { on: current === i, done: stepDone(project, i), lock: !stepUnlocked(project, i) },
      ]"
      :data-testid="`step-tab-${s.key}`"
      @click="click(i)"
    >
      <span class="n">{{ stepDone(project, i) && current !== i ? '✓' : String(i + 1) }}</span>
      {{ s.name }}
    </div>
  </nav>
</template>

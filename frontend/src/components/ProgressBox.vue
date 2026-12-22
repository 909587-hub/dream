<script setup lang="ts">
import { computed } from 'vue'
import { useJobStore } from '../stores/job'
import { useUiStore } from '../stores/ui'

const props = defineProps<{ projectId: string }>()
const job = useJobStore()
const ui = useUiStore()
const active = computed(() => job.activeFor(props.projectId))

async function onCancel(): Promise<void> {
  try {
    await job.cancel(props.projectId)
  } catch (e) {
    ui.notify(e instanceof Error ? e.message : String(e), true)
  }
}
</script>

<template>
  <div v-if="active" class="prog" data-testid="progress-box">
    <span class="spin"></span>
    <span class="prog-msg">{{ active.message }}</span>
    <span class="spacer"></span>
    <button class="btn sm" data-testid="cancel-job" @click="onCancel">取消任务</button>
  </div>
</template>

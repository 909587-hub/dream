<script setup lang="ts">
import { useJobStore } from '../stores/job'
import { useUiStore } from '../stores/ui'

const job = useJobStore()
const ui = useUiStore()

async function onCancel(): Promise<void> {
  try {
    await job.cancel()
  } catch (e) {
    ui.notify(e instanceof Error ? e.message : String(e), true)
  }
}
</script>

<template>
  <div v-if="job.active" class="prog" data-testid="progress-box">
    <span class="spin"></span>
    <span class="prog-msg">{{ job.active.message }}</span>
    <span class="spacer"></span>
    <button class="btn sm" data-testid="cancel-job" @click="onCancel">取消任务</button>
  </div>
</template>

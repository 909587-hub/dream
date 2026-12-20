<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import AppSidebar from './components/AppSidebar.vue'
import LightboxView from './components/LightboxView.vue'
import NewTopicModal from './components/NewTopicModal.vue'
import ToastHost from './components/ToastHost.vue'
import { useHealthStore } from './stores/health'
import { useProjectsStore } from './stores/projects'
import { useUiStore } from './stores/ui'

const health = useHealthStore()
const projects = useProjectsStore()
const ui = useUiStore()

function onKeydown(e: KeyboardEvent): void {
  if (e.key === 'Escape') ui.escape()
}

onMounted(() => {
  if (!health.data && !health.loading) void health.load()
  void projects.loadList()
  window.addEventListener('keydown', onKeydown)
})

onUnmounted(() => {
  window.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <div class="shell">
    <AppSidebar />
    <main class="main">
      <router-view />
    </main>
    <NewTopicModal />
    <LightboxView />
    <ToastHost />
  </div>
</template>

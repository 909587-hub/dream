<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useProjectsStore } from '../stores/projects'
import { useUiStore } from '../stores/ui'

const route = useRoute()
const router = useRouter()
const projects = useProjectsStore()
const ui = useUiStore()
const expanded = ref(false)
const query = ref('')
const filtered = computed(() => {
  const term = query.value.trim().toLowerCase()
  return projects.list.filter(project => `${project.title || ''} ${project.topic}`.toLowerCase().includes(term))
})
watch(() => route.fullPath, () => { expanded.value = false })

const currentId = computed(() => (route.name === 'workbench' ? String(route.params.id || '') : ''))

function openProject(id: string): void {
  expanded.value = false
  void router.push({ name: 'workbench', params: { id } })
}
</script>

<template>
  <aside class="side" :class="{ expanded }" @keydown.esc="expanded = false">
    <div class="side-bar">
      <router-link class="brand" to="/" title="返回创作首页" @click="expanded = false">
        <svg width="30" height="30" viewBox="0 0 30 30" aria-hidden="true">
          <rect width="30" height="30" rx="9" fill="var(--ac)" />
          <path d="M8 21l1-5L19 6l4 4-10 10-5 1zm9-13 4 4M16 22h7" fill="none" stroke="white" stroke-width="1.7" stroke-linejoin="round" />
        </svg>
        <h1>AI 文章工作台</h1>
      </router-link>
      <button class="btn menu-toggle" :aria-expanded="expanded" @click="expanded = !expanded">
        {{ expanded ? '收起菜单' : '项目与设置' }}
      </button>
    </div>

    <button class="btn primary block side-new" data-testid="new-topic" @click="ui.openNewTopic()">
      + 新建选题
    </button>

    <div class="side-projects">
      <div class="side-title">我的项目 · {{ projects.list.length }}</div>
      <input v-if="projects.list.length" v-model="query" class="project-search" type="search"
        placeholder="搜索标题或选题" aria-label="搜索标题或选题" @keydown.esc.stop="query = ''" />
      <div class="plist" data-testid="project-list">
        <div v-if="!projects.list.length" class="hint">还没有项目</div>
        <div v-else-if="!filtered.length" class="hint">没有匹配的项目，试试其他关键词</div>
        <button
          v-for="p in filtered"
          :key="p.id"
          :class="['pitem', { on: currentId === p.id }]"
          :data-testid="`project-${p.id}`"
          @click="openProject(p.id)"
        >
          <span class="t" :title="p.title || p.topic">{{ p.title || p.topic }}</span>
          <span class="m">
            <span>{{ p.step + Number(!!p.topicConfirmed) }}/7</span>
            <span class="bar"><i :style="{ width: `${((p.step + Number(!!p.topicConfirmed)) / 7) * 100}%` }"></i></span>
            <span v-if="p.words">{{ p.words }}字</span>
          </span>
        </button>
      </div>
    </div>

    <div class="side-foot">
      <router-link class="btn block side-settings" to="/settings" @click="expanded = false">
        <span aria-hidden="true">⚙</span> 设置
      </router-link>
    </div>
  </aside>
</template>

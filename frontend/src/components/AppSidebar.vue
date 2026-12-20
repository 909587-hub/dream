<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useHealthStore } from '../stores/health'
import { useProjectsStore } from '../stores/projects'
import { useUiStore } from '../stores/ui'

const route = useRoute()
const router = useRouter()
const health = useHealthStore()
const projects = useProjectsStore()
const ui = useUiStore()

const currentId = computed(() => (route.name === 'workbench' ? String(route.params.id || '') : ''))

const searchRow = computed(() => {
  const search = health.data?.search || []
  const net = search.find((s) => s.provider !== 'mock')
  const live = Boolean(net?.ready && net?.probed)
  const untested = Boolean(net?.ready && !net?.probed)
  return {
    live,
    untested,
    label: live ? (net?.label ?? '联网搜索') : untested ? '待实测' : '未开通（占位兜底）',
    symbol: live ? '✓' : untested ? '?' : '!',
    cls: live ? 'ok' : 'warn',
    title: untested
      ? '凭证已配置，但还没发起过真实检索，开通状态未知'
      : (net?.reason ?? ''),
  }
})

function openProject(id: string): void {
  void router.push({ name: 'workbench', params: { id } })
}
</script>

<template>
  <aside class="side">
    <div class="brand">
      <span class="dot"></span>
      <h1>AI 文章工作台</h1>
    </div>

    <button class="btn primary block" data-testid="new-topic" @click="ui.openNewTopic()">
      + 新建选题
    </button>

    <div>
      <div class="side-title">项目</div>
      <div class="plist" data-testid="project-list">
        <div v-if="!projects.list.length" class="hint">还没有项目</div>
        <div
          v-for="p in projects.list"
          :key="p.id"
          :class="['pitem', { on: currentId === p.id }]"
          :data-testid="`project-${p.id}`"
          @click="openProject(p.id)"
        >
          <div class="t" :title="p.title || p.topic">{{ p.title || p.topic }}</div>
          <div class="m">
            <span>{{ p.step }}/6</span>
            <span class="bar"><i :style="{ width: `${(p.step / 6) * 100}%` }"></i></span>
            <span v-if="p.words">{{ p.words }}字</span>
          </div>
        </div>
      </div>
    </div>

    <div class="side-foot">
      <div class="side-title">模型与服务</div>
      <div v-if="health.data" class="health" data-testid="health-panel">
        <div
          v-for="r in health.data.roles"
          :key="r.role"
          class="h"
          :title="r.reason || `${r.provider} / ${r.model}`"
        >
          <b>{{ r.label || r.role }}</b>
          <span class="mdl">{{ r.model || '' }}</span>
          <span :class="['st', r.ready ? 'ok' : 'no']">{{ r.ready ? '✓' : '✗' }}</span>
        </div>
        <div class="h" :title="searchRow.title">
          <b>联网搜索</b>
          <span class="mdl">{{ searchRow.label }}</span>
          <span :class="['st', searchRow.cls]">{{ searchRow.symbol }}</span>
        </div>
      </div>
      <div v-else-if="health.error" class="hint err">{{ health.error }}</div>
      <div v-else class="hint">正在检查后端…</div>
      <div class="hint">
        改模型请编辑 <code>config/models.json</code> ·
        <router-link class="hint-link" to="/settings">详情</router-link>
      </div>
    </div>
  </aside>
</template>

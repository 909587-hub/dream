<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { previewUrl } from '../api/projects'
import { useHealthStore } from '../stores/health'
import { useProjectsStore } from '../stores/projects'
import { useUiStore } from '../stores/ui'
import type { Project } from '../types/project'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ go: [step: 'cover'] }>()
const projects = useProjectsStore()
const health = useHealthStore()
const ui = useUiStore()

const theme = ref(props.project.layout?.theme || 'clean')
const insertAt = ref('after-first-paragraph')
const showCredits = ref(true)
const showSources = ref(true)
const laying = ref(false)
const previewTick = ref(0)

const themes = computed(() =>
  health.data?.themes?.length ? health.data.themes : [{ key: 'clean', label: '简洁白' }],
)

watch(
  () => [props.project.id, props.project.layout?.theme] as const,
  () => {
    theme.value = props.project.layout?.theme || 'clean'
    previewTick.value += 1
  },
)

async function runLayout(): Promise<void> {
  if (laying.value) return
  laying.value = true
  try {
    await projects.layout({
      theme: theme.value,
      insertAt: insertAt.value,
      showCredits: showCredits.value,
      showSources: showSources.value,
    })
    previewTick.value += 1
    ui.notify('排版已更新')
  } catch (e) {
    ui.notify(e instanceof Error ? e.message : String(e), true)
  } finally {
    laying.value = false
  }
}

async function copyMarkdown(): Promise<void> {
  if (!props.project.layout) return
  try {
    await navigator.clipboard.writeText(props.project.layout.markdown)
    ui.notify('完整 Markdown 已复制')
  } catch {
    ui.notify('复制失败，请手动选择文本复制', true)
  }
}
</script>

<template>
  <div class="card">
    <h3>排版</h3>
    <p class="desc">把正文、选定配图、图片来源和参考资料合成最终稿，可直接预览和导出。</p>
    <div class="row">
      <div>
        <label>主题</label>
        <select v-model="theme" data-testid="layout-theme">
          <option v-for="t in themes" :key="t.key" :value="t.key">{{ t.label }}</option>
        </select>
      </div>
      <div class="grow">
        <label>配图位置</label>
        <select v-model="insertAt">
          <option value="after-first-paragraph">首段之后（推荐）</option>
          <option value="after-heading">紧跟小标题</option>
        </select>
      </div>
    </div>
    <label style="display: flex; align-items: center; gap: 7px">
      <input v-model="showCredits" type="checkbox" style="width: auto" />
      <span>显示图片来源署名</span>
    </label>
    <label style="display: flex; align-items: center; gap: 7px; margin-top: 6px">
      <input v-model="showSources" type="checkbox" style="width: auto" />
      <span>文末附参考资料列表</span>
    </label>
    <div class="acts">
      <button
        :class="['btn', { primary: !project.layout }]"
        data-testid="run-layout"
        :disabled="laying"
        @click="runLayout"
      >
        {{ project.layout ? '重新排版' : '开始排版' }}
      </button>
      <button
        v-if="project.layout"
        class="btn primary"
        data-testid="next-cover"
        @click="emit('go', 'cover')"
      >
        下一步：生成封面 →
      </button>
      <button v-if="project.layout" class="btn" @click="copyMarkdown">复制 Markdown</button>
    </div>
  </div>

  <template v-if="project.layout">
    <div class="card">
      <h3>预览</h3>
      <p class="desc">
        {{ project.layout.words }} 字 · {{ project.layout.imageCount }} 张配图{{
          project.cover?.chosenId ? ' · 含封面' : ''
        }}
      </p>
      <iframe
        :key="previewTick"
        class="frame"
        :src="previewUrl(project.id)"
        sandbox="allow-same-origin allow-popups"
        data-testid="preview-frame"
      ></iframe>
    </div>
  </template>
</template>

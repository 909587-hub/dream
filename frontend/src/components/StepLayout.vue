<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { previewUrl } from '../api/projects'
import { readPreferences } from '../utils/preferences'
import { useHealthStore } from '../stores/health'
import { useProjectsStore } from '../stores/projects'
import { useSkillStore } from '../stores/skill'
import { useUiStore } from '../stores/ui'
import type { Project } from '../types/project'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ go: [step: 'cover'] }>()
const projects = useProjectsStore()
const skillStore = useSkillStore()
const health = useHealthStore()
const ui = useUiStore()

const theme = ref('clean')
const insertAt = ref('after-first-paragraph')
const showCredits = ref(false)
const showSources = ref(false)
const showContents = ref(false)
const showFollow = ref(false)
const laying = ref(false)
const previewTick = ref(0)
const narrow = ref(false)
const changed = computed(() => {
  const saved = props.project.layout
  const options = saved?.options
  return !!saved && (theme.value !== saved.theme ||
    insertAt.value !== (options?.insertAt ?? 'after-first-paragraph') ||
    showCredits.value !== !!options?.showCredits || showSources.value !== !!options?.showSources ||
    showContents.value !== !!options?.showContents || showFollow.value !== !!options?.showFollow)
})

const themes = computed(() =>
  health.data?.themes?.length ? health.data.themes : [{ key: 'clean', label: '简洁白' }],
)

watch(
  () => [props.project.id, props.project.layout] as const,
  () => {
    const options = props.project.layout?.options
    theme.value = props.project.layout?.theme || readPreferences().theme
    insertAt.value = options?.insertAt ?? 'after-first-paragraph'
    showCredits.value = options?.showCredits ?? false
    showSources.value = options?.showSources ?? false
    showContents.value = options?.showContents ?? false
    showFollow.value = options?.showFollow ?? false
    previewTick.value += 1
  },
  { immediate: true },
)

watch(
  [() => props.project.id, theme, insertAt, showCredits, showSources, showContents, showFollow],
  () => {
    skillStore.setDraft(props.project.id, 'layout', {
      options: {
        theme: theme.value,
        insertAt: insertAt.value,
        showCredits: showCredits.value,
        showSources: showSources.value,
        showContents: showContents.value,
        showFollow: showFollow.value,
      },
    })
  },
  { immediate: true },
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
      showContents: showContents.value,
      showFollow: showFollow.value,
    })
    ui.notify('排版已更新')
  } catch (e) {
    ui.notify(e instanceof Error ? e.message : String(e), true)
  } finally {
    laying.value = false
  }
}
</script>

<template>
  <aside class="card layout-controls step-actions" aria-label="排版操作栏">
    <h3>排版设置</h3>
    <p class="desc">选择主题和配图位置，按需添加以下内容。</p>
    <div class="row">
      <div>
        <label for="layout-theme">主题</label>
        <select id="layout-theme" v-model="theme" data-testid="layout-theme">
          <option v-for="t in themes" :key="t.key" :value="t.key">{{ t.label }}</option>
        </select>
      </div>
      <div class="grow">
        <label for="image-position">配图位置</label>
        <select id="image-position" v-model="insertAt">
          <option value="after-first-paragraph">首段之后（推荐）</option>
          <option value="after-heading">紧跟小标题</option>
        </select>
      </div>
    </div>
    <label class="check">
      <input v-model="showCredits" type="checkbox" />
      <span>显示图片来源署名</span>
    </label>
    <label class="check">
      <input v-model="showContents" type="checkbox" data-testid="layout-contents" />
      <span>本文看点 <small>至少两个章节</small></span>
    </label>
    <label class="check">
      <input v-model="showSources" type="checkbox" />
      <span>参考资料与正文引用编号</span>
    </label>
    <label class="check">
      <input v-model="showFollow" type="checkbox" data-testid="layout-follow" />
      <span>文末添加公众号关注引导</span>
    </label>
    <p v-if="changed" class="note warn" role="status">设置尚未应用，预览和导出仍是上次排版。</p>
    <div class="acts">
      <button
        :class="['btn', { primary: !project.layout || changed }]"
        data-testid="run-layout"
        :disabled="laying"
        @click="runLayout"
      >
        {{ laying ? '排版中…' : changed ? '应用更改' : project.layout ? '重新排版' : '开始排版' }}
      </button>
      <button
        v-if="project.layout"
        class="btn" :class="{ primary: !changed }" :disabled="laying || changed"
        data-testid="next-cover"
        @click="emit('go', 'cover')"
      >
        下一步：生成封面 →
      </button>
    </div>
  </aside>

  <template v-if="project.layout">
    <div class="card layout-preview">
      <div class="preview-tools">
        <span>{{ project.layout.words }} 字 · {{ project.layout.imageCount }} 张配图{{ project.cover?.chosenId ? ' · 含封面' : '' }}</span>
        <div class="width-switch" role="group" aria-label="预览宽度">
          <button :aria-pressed="!narrow" @click="narrow = false">适应窗口</button>
          <button :aria-pressed="narrow" @click="narrow = true">手机</button>
        </div>
      </div>
      <iframe
        title="排版预览"
        :class="{ narrow }"
        :key="previewTick"
        class="frame"
        :src="previewUrl(project.id)"
        sandbox="allow-same-origin allow-popups"
        data-testid="preview-frame"
      ></iframe>
    </div>
  </template>
</template>

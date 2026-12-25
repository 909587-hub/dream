<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { readPreferences } from '../utils/preferences'
import DegradedNote from './DegradedNote.vue'
import { useStepJob } from '../composables/useStepJob'
import { useProjectsStore } from '../stores/projects'
import { useSkillStore } from '../stores/skill'
import { useUiStore } from '../stores/ui'
import type { IllustrationCandidate, IllustrationSection, Project } from '../types/project'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ go: [step: 'layout'] }>()
const projects = useProjectsStore()
const skillStore = useSkillStore()
const ui = useUiStore()
const { job, runStep } = useStepJob()
const preferences = readPreferences()
const verify = ref(preferences.verify)
const fallback = ref(preferences.fallback)
watch(
  [() => props.project.id, verify, fallback],
  () => {
    skillStore.setDraft(props.project.id, 'illustrate', {
      verify: verify.value,
      fallback: fallback.value,
    })
  },
  { immediate: true },
)
const queries = ref<Record<string, string>>({})
watch(() => props.project.id, () => { queries.value = {} })
const uploading = ref('')
const busy = computed(() => !!uploading.value || job.busyFor(props.project.id))
const sections = computed<IllustrationSection[]>(() => {
  const saved = props.project.illustrations?.sections ?? []
  return props.project.article?.sections.map(section =>
    saved.find(item => item.sectionId === section.id) ?? {
      sectionId: section.id, heading: section.heading, candidates: [], query: '', chosenId: null,
    }) ?? saved
})

async function upload(sectionId: string, event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || busy.value) return
  if (file.size > 10 * 1024 * 1024) return ui.notify('图片不能超过 10 MB', true)
  uploading.value = sectionId
  try {
    await projects.uploadImage(sectionId, file)
    ui.notify('图片已上传并选中，请重新排版查看效果')
  } catch (error) {
    ui.notify(error instanceof Error ? error.message : String(error), true)
  } finally {
    uploading.value = ''
  }
}

async function find(sectionId?: string, generate = false): Promise<void> {
  if (busy.value) return
  await runStep('illustrate', {
    verify: verify.value, fallback: fallback.value,
    sectionId, generate, query: sectionId ? queries.value[sectionId]?.trim() : undefined,
  })
}

async function toggleLock(section: IllustrationSection): Promise<void> {
  try {
    await projects.chooseImage(section.sectionId, section.chosenId, !section.locked)
  } catch (error) {
    ui.notify(error instanceof Error ? error.message : String(error), true)
  }
}

async function choose(sec: IllustrationSection, c: IllustrationCandidate): Promise<void> {
  if (busy.value || sec.locked) return
  try {
    await projects.chooseImage(sec.sectionId, sec.chosenId === c.id ? null : c.id)
  } catch (e) {
    ui.notify(e instanceof Error ? e.message : String(e), true)
  }
}

function onImgError(e: Event): void {
  const img = e.target as HTMLImageElement | null
  if (img) img.style.opacity = '.25'
}
</script>

<template>
  <aside class="card step-actions" aria-label="配图操作栏">
    <h3>章节配图</h3>
    <p class="desc">
      可自动找图，也可直接为每章上传 JPG、PNG 或 WebP 图片，单张不超过 10 MB。上传后自动选中；点击图片可查看大图，点击卡片信息可换图或取消。
    </p>
    <label class="check">
      <input v-model="verify" data-testid="verify-images" type="checkbox" />
      <span>逐图视觉审核（增加用量和等待时间）</span>
    </label>
    <label class="check">
      <input v-model="fallback" type="checkbox" />
      <span>{{ verify ? '没有合适原图' : '没有原图' }}时自动生成 AI 示意图（增加生图用量）</span>
    </label>
    <p class="desc">
      {{ verify ? '先审核资料搜集阶段保存的图片；有合适的直接选用，都不合适时再按检索词搜图或换词。' : '关闭审核后，原图需手动选择。' }}锁定的章节不会重新找图。
    </p>
    <div class="acts">
      <button
        :class="['btn', { primary: !project.illustrations }]"
        data-testid="run-illustrate"
        :disabled="busy || sections.every(section => section.locked)"
        @click="find()"
      >
        {{ project.illustrations ? '重新找图' : '开始找图' }}
      </button>
      <button
        v-if="project.illustrations"
        class="btn primary"
        data-testid="next-layout"
        :disabled="busy"
        @click="emit('go', 'layout')"
      >
        下一步：排版 →
      </button>
    </div>
  </aside>

    <DegradedNote v-if="project.illustrations" :degraded="project.illustrations.degraded" :note="project.illustrations.note" />
    <div
      v-for="sec in sections"
      :key="sec.sectionId"
      class="ill"
      :data-testid="`ill-section-${sec.sectionId}`"
    >
      <div class="ill-hd">
        <h4>{{ sec.heading }}</h4>
        <span class="desc" style="margin: 0">{{ sec.candidates.length }} 个候选</span>
        <button v-if="sec.chosenId" class="btn sm" :disabled="busy" @click="toggleLock(sec)">{{ sec.locked ? '解锁' : '锁定配图' }}</button>
        <label v-if="!sec.locked" class="btn sm upload-image" :class="{ off: busy }">
          {{ uploading === sec.sectionId ? '上传中…' : '上传图片' }}
          <input type="file" accept="image/jpeg,image/png,image/webp" :disabled="busy"
            :aria-label="`为${sec.heading}上传图片`" @change="upload(sec.sectionId, $event)" />
        </label>
      </div>
      <div v-if="sec.query" class="ill-q">检索词：{{ sec.query }}</div>
      <div v-if="!sec.locked" class="image-search">
        <input v-model="queries[sec.sectionId]" maxlength="160" placeholder="自定义检索词或画面描述（选填）" :disabled="busy" @keydown.enter="find(sec.sectionId)" />
        <button class="btn sm" :disabled="busy" @click="find(sec.sectionId)">本节找图</button>
        <button class="btn sm" :disabled="busy" @click="find(sec.sectionId, true)">AI 生图</button>
      </div>
      <p v-if="sec.error && sec.candidates.length && !sec.locked" class="desc">{{ sec.error }}</p>

      <div v-if="!sec.candidates.length" class="desc" style="margin: 0">
        {{ sec.error || '暂无配图，可上传本地图片或自动找图。' }}
      </div>
      <div v-else class="cands">
        <div
          v-for="(c, ci) in sec.candidates"
          :key="c.id"
          :class="['cand', { on: sec.chosenId === c.id }]"
          :data-testid="`cand-${sec.sectionId}-${ci}`"
          @click="choose(sec, c)"
        >
          <img
            :src="c.imageUrl"
            :alt="c.caption || ''"
            loading="lazy"
            title="点击查看大图"
            @click.stop="ui.openLightbox(c.imageUrl)"
            @error="onImgError"
          />
          <div class="info">
            <div v-if="c.visionReason">{{ c.visionReason }}</div>
            <div class="cap">{{ c.caption || c.pageTitle || (c.kind === 'uploaded' ? sec.heading : '（无图注）') }}</div>
            <div class="bot">
              <span :class="['k', c.kind === 'generated' ? 'gen' : 'org']">
                {{ c.kind === 'generated' ? 'AI 生成' : c.kind === 'uploaded' ? '本地上传' : c.sourceIndex !== undefined ? '资料图' : '原图' }}
              </span>
              <span>{{ c.width ? `${c.width}×${c.height}` : c.siteName || '' }}</span>
              <span v-if="c.visionOk === true" :title="c.visionReason || ''">审核通过</span>
              <span v-else-if="c.visionOk === false" :title="c.visionReason || ''">不合适</span>
              <span v-else-if="c.kind === 'original'">未审核</span>
              <span class="links">
                <a
                  v-if="c.pageUrl"
                  :href="c.pageUrl"
                  target="_blank"
                  rel="noreferrer"
                  title="查看来源页"
                  @click.stop
                  >来源↗</a
                >
                <a href="#" title="查看大图" @click.prevent.stop="ui.openLightbox(c.imageUrl)">放大</a>
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
</template>

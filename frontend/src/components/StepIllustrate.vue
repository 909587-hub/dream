<script setup lang="ts">
import { ref } from 'vue'
import DegradedNote from './DegradedNote.vue'
import { useStepJob } from '../composables/useStepJob'
import { useProjectsStore } from '../stores/projects'
import { useUiStore } from '../stores/ui'
import type { IllustrationCandidate, IllustrationSection, Project } from '../types/project'

defineProps<{ project: Project }>()
const emit = defineEmits<{ go: [step: 'layout'] }>()
const projects = useProjectsStore()
const ui = useUiStore()
const { job, runStep } = useStepJob()
const verify = ref(false)

async function find(): Promise<void> {
  if (job.busy) return
  await runStep('illustrate', { verify: verify.value })
}

async function choose(sec: IllustrationSection, c: IllustrationCandidate): Promise<void> {
  if (job.busy) return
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
  <div class="card">
    <h3>章节配图</h3>
    <p class="desc">
      按章节检索新闻报道页和官网页面，抓取页面里的原图并校验尺寸可用性，优先权威来源。点击缩略图即可换图；实在找不到原图时才回退
      AI 生成示意图。
    </p>
    <label style="display: flex; align-items: center; gap: 7px; margin: 0">
      <input
        v-model="verify"
        data-testid="verify-images"
        type="checkbox"
        style="width: auto"
      />
      <span>用视觉模型逐张核对是否贴题（更准，但明显更慢）</span>
    </label>
    <div class="acts">
      <button
        :class="['btn', { primary: !project.illustrations }]"
        data-testid="run-illustrate"
        :disabled="job.busy"
        @click="find"
      >
        {{ project.illustrations ? '重新找图' : '开始找图' }}
      </button>
      <button
        v-if="project.illustrations"
        class="btn primary"
        data-testid="next-layout"
        @click="emit('go', 'layout')"
      >
        下一步：排版 →
      </button>
    </div>
  </div>

  <template v-if="project.illustrations">
    <DegradedNote :degraded="project.illustrations.degraded" :note="project.illustrations.note" />
    <div
      v-for="sec in project.illustrations.sections"
      :key="sec.sectionId"
      class="ill"
      :data-testid="`ill-section-${sec.sectionId}`"
    >
      <div class="ill-hd">
        <h4>{{ sec.heading }}</h4>
        <span class="desc" style="margin: 0">{{ sec.candidates.length }} 个候选</span>
      </div>
      <div class="ill-q">检索词：{{ sec.query }}</div>

      <div v-if="!sec.candidates.length" class="note err" style="margin: 0">
        {{ sec.error || '未找到配图' }}
      </div>
      <div v-else class="cands">
        <div
          v-for="(c, ci) in sec.candidates"
          :key="c.id"
          :class="['cand', { on: sec.chosenId === c.id }]"
          :data-testid="`cand-${sec.sectionId}-${ci}`"
          @click="choose(sec, c)"
        >
          <img :src="c.imageUrl" :alt="c.caption || ''" loading="lazy" @error="onImgError" />
          <div class="info">
            <div class="cap">{{ c.caption || c.pageTitle || '（无图注）' }}</div>
            <div class="bot">
              <span :class="['k', c.kind === 'generated' ? 'gen' : 'org']">
                {{ c.kind === 'generated' ? 'AI 生成' : '原图' }}
              </span>
              <span>{{ c.width ? `${c.width}×${c.height}` : c.siteName || '' }}</span>
              <span v-if="c.visionFit != null" :title="c.visionReason || ''">
                贴合 {{ c.visionFit }}
              </span>
              <a
                v-if="c.pageUrl"
                :href="c.pageUrl"
                target="_blank"
                rel="noreferrer"
                title="查看来源页"
                @click.stop
                >来源↗</a
              >
              <a
                v-else
                href="#"
                title="放大"
                @click.prevent.stop="ui.openLightbox(c.imageUrl)"
                >放大</a
              >
            </div>
          </div>
        </div>
      </div>
    </div>
  </template>
</template>

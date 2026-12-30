<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useStepJob } from '../composables/useStepJob'
import { useHealthStore } from '../stores/health'
import { useProjectsStore } from '../stores/projects'
import { useSkillStore } from '../stores/skill'
import { useUiStore } from '../stores/ui'
import type { Project } from '../types/project'
import { readPreferences } from '../utils/preferences'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ go: [step: 'layout'] }>()
const projects = useProjectsStore()
const skillStore = useSkillStore()
const health = useHealthStore()
const ui = useUiStore()
const { job, runStep } = useStepJob()

const fonts = computed(() =>
  health.data?.coverFonts?.length
    ? health.data.coverFonts
    : [{ key: 'auto', label: '自动匹配风格' }],
)

const matCount = computed(
  () =>
    (props.project.illustrations?.sections || []).filter((s) => {
      const c = (s.candidates || []).find((x) => x.id === s.chosenId)
      return c?.kind === 'original'
    }).length,
)

const font = ref(props.project.cover?.font || 'auto')
const count = ref(readPreferences().count)
const size = ref('1880x800')
const extra = ref('')
const useMaterials = ref(matCount.value > 0)

watch(matCount, (n) => {
  useMaterials.value = n > 0
})

watch(
  () => props.project.id,
  () => {
    font.value = props.project.cover?.font || 'auto'
    extra.value = ''
  },
)

const cover = computed(() => props.project.cover)
const okVariants = computed(() => (cover.value?.variants || []).filter((v) => v.imageUrl))
const failedVariants = computed(() => (cover.value?.variants || []).filter((v) => v.error))

const briefRows = computed(() => {
  const b = cover.value?.brief
  if (!b) return []
  return (
    [
      ['事件', b.event],
      ['公司/机构', b.company],
      ['人物', b.people],
      ['工具/产品', b.tool],
      ['创意', b.concept],
      ['主体', b.subject],
      ['构图', b.scene],
      ['色调', b.palette],
      ['氛围', b.mood],
      ['正文依据', b.evidence],
      ['关键信息', b.keyInfo],
    ] as const
  ).filter(([, v]) => Boolean(v))
})

watch(
  [() => props.project.id, font, count, size, extra, useMaterials],
  () => {
    skillStore.setDraft(props.project.id, 'cover', {
      options: {
        font: font.value,
        count: Number(count.value),
        size: size.value,
        extra: extra.value,
        useMaterials: useMaterials.value,
      },
    })
  },
  { immediate: true },
)

async function generate(): Promise<void> {
  if (job.busyFor(props.project.id)) return
  await runStep('cover', {
    options: {
      font: font.value,
      count: Number(count.value),
      size: size.value,
      extra: extra.value,
      useMaterials: useMaterials.value,
    },
  })
}

async function choose(variantId: string): Promise<void> {
  if (job.busyFor(props.project.id)) return
  try {
    await projects.chooseCover(variantId)
    ui.notify('封面已选用')
  } catch (e) {
    ui.notify(e instanceof Error ? e.message : String(e), true)
  }
}
</script>

<template>
  <aside class="card step-actions" aria-label="封面操作栏">
    <h3>封面生成</h3>
    <p class="desc">
      先让文本模型读完正文，提取文中的公司、人物、工具和具体事件，并按文章体裁自动匹配封面风格（热点新闻、深度解读、科技发布、观点评论各对应不同视觉风格）；
      再把创意连同文中的真实配图素材一起交给图片模型出图，出图后由视觉模型审核封面是否吸引眼球、是否与内容匹配，再决定是否需要叠加关键信息文字和装饰。
    </p>
    <div class="row">
      <div>
        <label>叠加字体（均为开源可商用）</label>
        <select v-model="font" data-testid="cover-font">
          <option v-for="f in fonts" :key="f.key" :value="f.key">{{ f.label }}</option>
        </select>
      </div>
      <div>
        <label>出图数量</label>
        <select v-model.number="count" data-testid="cover-count">
          <option v-for="n in [1, 2, 3, 4]" :key="n" :value="n">{{ n }} 张</option>
        </select>
      </div>
      <div>
        <label>尺寸</label>
        <select v-model="size" data-testid="cover-size">
          <option value="1880x800">2.35:1 公众号封面（1880×800）</option>
          <option value="1080x1080">1:1 转发卡片（1080×1080）</option>
          <option value="2048x1152">16:9</option>
          <option value="1536x1152">4:3</option>
          <option value="1440x1920">3:4 竖版</option>
        </select>
      </div>
    </div>
    <label>额外要求</label>
    <input v-model="extra" data-testid="cover-extra" placeholder="例如：以冷色调为主，画面中心留白" />
    <label class="check">
      <input v-model="useMaterials" type="checkbox" :disabled="matCount === 0" />
      <span>{{
        matCount > 0 ? `用文中 ${matCount} 张真实配图作参考素材` : '文中暂无真实原图可作素材'
      }}</span>
    </label>
    <div class="acts">
      <button
        :class="['btn', { primary: !cover }]"
        data-testid="run-cover"
        :disabled="job.busyFor(project.id)"
        @click="generate"
      >
        {{ cover ? '重新生成封面' : '生成封面' }}
      </button>
      <button
        v-if="cover?.chosenId"
        class="btn"
        data-testid="back-layout"
        @click="emit('go', 'layout')"
      >
        ← 回到排版看成稿
      </button>
    </div>
  </aside>

  <template v-if="cover">
    <div v-if="cover.error" class="note err" data-testid="cover-error">{{ cover.error }}</div>

    <div v-if="cover.brief" class="card">
      <h3>封面创意</h3>
      <div class="brief">
        <div v-for="[k, v] in briefRows" :key="k"><b>{{ k }}</b>{{ v }}</div>
      </div>
      <div v-if="cover.materials?.length">
        <label>参考素材（{{ cover.materials.length }} 张，来自文中真实配图）</label>
        <div class="mats">
          <img
            v-for="(m, i) in cover.materials"
            :key="i"
            :src="m"
            alt=""
            @click="ui.openLightbox(m)"
          />
        </div>
      </div>
    </div>

    <div v-if="okVariants.length" class="card">
      <h3>选择封面</h3>
      <p class="desc">点击选用，排版预览会立即带上封面。</p>
      <div class="covers">
        <div
          v-for="(v, i) in okVariants"
          :key="v.id"
          :class="['cv', { on: cover.chosenId === v.id }]"
          :data-testid="`cover-variant-${i}`"
          @click="choose(v.id)"
        >
          <img :src="v.imageUrl" alt="封面" />
          <div class="info">
            <span>{{ cover.chosenId === v.id ? '✓ 已选用' : '点击选用' }}</span>
            <span class="spacer"></span>
            <span>{{ v.size || '' }}</span>
            <a href="#" @click.prevent.stop="ui.openLightbox(v.imageUrl || '')">放大</a>
          </div>
        </div>
      </div>
    </div>

    <div v-if="failedVariants.length" class="note err">
      {{ failedVariants.length }} 张生成失败：{{ failedVariants[0]?.error }}
    </div>
  </template>
</template>

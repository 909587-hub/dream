<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import DegradedNote from './DegradedNote.vue'
import { useStepJob } from '../composables/useStepJob'
import { useSkillStore } from '../stores/skill'
import { useUiStore } from '../stores/ui'
import type { Project } from '../types/project'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ go: [step: 'topic' | 'outline'] }>()
const { job, runStep } = useStepJob()
const skillStore = useSkillStore()
const ui = useUiStore()
const research = computed(() => props.project.research)
const digest = computed(() => research.value?.digest ?? null)
const brief = computed(() => props.project.requirements.brief ?? research.value?.brief)
const changed = computed(() => research.value && JSON.stringify(brief.value) !== JSON.stringify(research.value.brief))
const busy = computed(() => job.busyFor(props.project.id))
const savedImages = computed(() => research.value?.images ?? [])
const fullCount = computed(() => (research.value?.sources ?? []).filter((s) => s.contentStatus === 'ok').length)
const gapText = ref('')
const manualUrl = ref('')
const manualTitle = ref('')
const manualContent = ref('')

watch(
  () => digest.value?.gaps,
  (gaps) => {
    gapText.value = (gaps ?? []).join('\n')
  },
  { immediate: true },
)

function sourceImages(index: number) {
  return savedImages.value.filter((im) => im.sourceIndex === index)
}

function contentLabel(s: { contentStatus?: string; contentLength?: number; content?: string }): string {
  if (s.contentStatus === 'ok') {
    return `全文已保存 ${s.contentLength ?? s.content?.length ?? 0} 字`
  }
  if (s.contentStatus === 'failed') return '全文抓取失败'
  if (s.contentStatus === 'duplicate') return '正文与其他资料重复'
  if (s.contentStatus === 'empty') return '未提取到正文'
  if (s.contentStatus === 'skipped') return '占位资料，未抓取'
  if (s.content) return `全文已保存 ${s.content.length} 字`
  return ''
}

watch(
  brief,
  (b) => {
    skillStore.setDraft(props.project.id, 'research', b?.theme ? { brief: { ...b } } : {})
  },
  { immediate: true, deep: true },
)

function confirmInvalidate(): boolean {
  if (!props.project.outline) return true
  return window.confirm('更新资料会清除原大纲、正文和后续成果，确定继续吗？')
}

async function start(): Promise<void> {
  if (busy.value) return
  if (props.project.outline && !window.confirm('重新搜集会清除原大纲、正文和后续成果，确定继续吗？')) return
  await runStep('research', brief.value?.theme ? { brief: brief.value } : {})
}

async function supplementGaps(): Promise<void> {
  if (busy.value || !research.value) return
  const lines = gapText.value.split(/\n+/).map((line) => line.trim()).filter(Boolean)
  if (!lines.length && !(digest.value?.gaps ?? []).length) {
    ui.notify('请先填写需要补搜的缺口或检索词', true)
    return
  }
  if (!confirmInvalidate()) return
  await runStep('research', lines.length ? { mode: 'gaps', gaps: lines } : { mode: 'gaps' })
}

async function addManual(): Promise<void> {
  if (busy.value) return
  const url = manualUrl.value.trim()
  const content = manualContent.value.trim()
  if (!url && !content) {
    ui.notify('请填写资料链接或粘贴正文内容', true)
    return
  }
  if (!confirmInvalidate()) return
  const ok = await runStep('research', {
    mode: 'manual',
    manual: { url, title: manualTitle.value.trim(), content },
  })
  if (ok) {
    manualUrl.value = ''
    manualTitle.value = ''
    manualContent.value = ''
  }
}
</script>

<template>
  <aside class="card step-actions" aria-label="资料操作栏">
    <h3>资料搜集</h3>
    <p class="desc">根据已确认的方向搜索事实、案例和反证。</p>
    <div class="acts">
      <button class="btn primary" data-testid="run-research" :disabled="busy" @click="start">{{ research ? '重新搜集资料' : '开始搜集资料' }}</button>
      <button class="btn" :disabled="busy" @click="emit('go', 'topic')">返回修改选题</button>
      <button v-if="research && !changed" class="btn" data-testid="next-outline" :disabled="busy" @click="emit('go', 'outline')">下一步：生成大纲 →</button>
    </div>
  </aside>
  <div class="card">
    <h3>{{ brief?.theme || project.topic }}</h3>
    <p v-if="brief?.question">{{ brief.question }}</p>
    <p v-if="brief?.avoid" class="desc">搜集时避开：{{ brief.avoid }}</p>
    <p v-if="changed" class="note warn">搜集方向已修改，下方仍是旧资料，请重新搜集。</p>
  </div>
  <template v-if="research">
    <DegradedNote :degraded="research.degraded" :note="research.note" />

    <template v-if="digest">
      <div v-if="digest.summary" class="card">
        <h3>资料概述</h3>
        <p class="desc" style="margin: 0" data-testid="digest-summary">{{ digest.summary }}</p>
        <div v-if="digest.angles.length" style="margin-top: 12px">
          <label style="margin-top: 0">建议切入角度</label>
          <div class="tags">
            <span v-for="(a, i) in digest.angles" :key="i" class="tag">{{ a }}</span>
          </div>
        </div>
      </div>

      <div v-if="digest.facts.length" class="card">
        <h3>关键事实（{{ digest.facts.length }}）</h3>
        <ul class="facts">
          <li v-for="(f, i) in digest.facts" :key="i">
            {{ f.point }} <span class="ref">[{{ f.sourceIndex ?? '?' }}]</span>
          </li>
        </ul>
      </div>

      <div v-if="digest.quotes.length" class="card">
        <h3>可用引述</h3>
        <ul class="facts">
          <li v-for="(q, i) in digest.quotes" :key="i">
            {{ q.speaker || '相关人士' }}：「{{ q.text }}」
            <span class="ref">[{{ q.sourceIndex ?? '?' }}]</span>
          </li>
        </ul>
      </div>

      <div v-if="digest.gaps.length" class="note warn">
        资料缺口（仅内部参考，不会写进正文）：{{ digest.gaps.join('；') }}
      </div>
    </template>

    <div v-if="research" class="card" data-testid="gap-supplement">
      <h3>补搜资料缺口{{ research.autoSupplemented ? '（已自动补搜一轮，仍有缺口可继续）' : '' }}</h3>
      <p class="desc">首次搜集完成后，若归纳出资料缺口，系统已自动换关键词补搜过一轮；若仍不足，可在此每行填写一个缺口或检索词继续人工补搜，留空则按上方归纳出的缺口补搜。补搜到的新资料会与原资料合并后重新归纳。</p>
      <label style="margin-top: 0">待补搜的缺口</label>
      <textarea v-model="gapText" rows="3" placeholder="例如：2026 年市场份额数据" data-testid="gap-input"></textarea>
      <div class="acts" style="margin-top: 12px">
        <button class="btn primary" data-testid="run-gap-search" :disabled="busy" @click="supplementGaps">按缺口补搜资料</button>
      </div>
    </div>

    <div v-if="research.sources.length" class="card">
      <h3>资料来源（{{ research.sources.length }}）</h3>
      <p class="desc">
        检索角度：{{ research.angles.join('　/　') }}
        <template v-if="fullCount"> · 已保存 {{ fullCount }} 篇全文</template>
      </p>
      <div class="srcs">
        <div
          v-for="(s, i) in research.sources"
          :key="i"
          class="src"
          data-testid="source-item"
        >
          <span class="idx">[{{ i }}]</span>
          <div class="src-body">
            <div class="t">{{ s.title }}</div>
            <div v-if="s.snippet" class="s">{{ s.snippet }}</div>
            <div class="meta">
              <a :href="s.url" target="_blank" rel="noreferrer">{{ s.site || s.url }}</a>
              <template v-if="s.date"> · {{ s.date }}</template>
              <template v-if="s.angle"> · 角度：{{ s.angle }}</template>
              <template v-if="contentLabel(s)"> · {{ contentLabel(s) }}</template>
              <template v-if="(s.contentStatus === 'failed' || s.contentStatus === 'duplicate') && s.contentError">（{{ s.contentError }}）</template>
            </div>
            <details v-if="s.content" class="src-full">
              <summary>查看全文（{{ s.contentLength ?? s.content.length }} 字{{ s.contentTruncated ? '，已截断' : '' }}）</summary>
              <div class="src-content">{{ s.content }}</div>
            </details>
            <div v-if="sourceImages(i).length" class="src-imgs">
              <figure v-for="im in sourceImages(i)" :key="im.id" class="src-img">
                <a :href="im.remoteUrl || im.imageUrl" target="_blank" rel="noreferrer">
                  <img :src="im.imageUrl" :alt="im.caption || im.pageTitle || ''" loading="lazy" />
                </a>
                <figcaption>
                  {{ im.caption || im.pageTitle || '配图' }}
                  <span v-if="im.saved" class="saved">已保存</span>
                </figcaption>
              </figure>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div v-if="savedImages.length" class="card" data-testid="research-images">
      <h3>已保存配图（{{ savedImages.length }}）</h3>
      <p class="desc">从资料网页提取并保存到本地素材库，后续配图和封面会优先复用。</p>
      <div class="img-grid">
        <figure v-for="im in savedImages" :key="im.id" class="asset-img">
          <a :href="im.remoteUrl || im.imageUrl" target="_blank" rel="noreferrer">
            <img :src="im.imageUrl" :alt="im.caption || im.pageTitle || ''" loading="lazy" />
          </a>
          <figcaption>
            <span class="cap">{{ im.caption || im.pageTitle || '配图' }}</span>
            <span class="meta">
              {{ im.siteName }}<template v-if="im.width"> · {{ im.width }}×{{ im.height }}</template>
              <template v-if="im.sourceIndex !== undefined"> · 资料 [{{ im.sourceIndex }}]</template>
            </span>
          </figcaption>
        </figure>
      </div>
    </div>
  </template>
  <div class="card" data-testid="manual-source">
    <h3>手动补充资料</h3>
    <p class="desc">贴入链接会自动抓取正文与配图；粘贴正文则直接作为资料使用。补充后会重新归纳素材包。</p>
    <label style="margin-top: 0">资料链接</label>
    <input v-model="manualUrl" type="url" placeholder="https://..." data-testid="manual-url" />
    <label>标题（可选）</label>
    <input v-model="manualTitle" type="text" placeholder="留空则使用网页标题" data-testid="manual-title" />
    <label>正文内容（可选，填写后不抓取链接）</label>
    <textarea v-model="manualContent" rows="4" placeholder="粘贴需要补充的正文或摘录" data-testid="manual-content"></textarea>
    <div class="acts" style="margin-top: 12px">
      <button class="btn primary" data-testid="add-manual-source" :disabled="busy" @click="addManual">添加资料</button>
    </div>
  </div>
</template>
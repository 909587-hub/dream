<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import AuthorPicker from './AuthorPicker.vue'
import { defaultAuthor } from '../utils/authors'
import { readPreferences } from '../utils/preferences'
import { useProjectsStore } from '../stores/projects'
import { useUiStore } from '../stores/ui'
import type { TopicPrefill } from '../stores/ui'

const ui = useUiStore()
const projects = useProjectsStore()
const router = useRouter()

const topic = ref('')
const author = ref(defaultAuthor())
const notes = ref('')
const words = ref(2000)
const extra = ref('')
const topicMeta = ref<TopicPrefill['topicMeta'] | undefined>(undefined)
const topicInput = ref<HTMLInputElement | null>(null)
const creating = ref(false)

watch(
  () => [ui.newTopicOpen, ui.newTopicPrefill] as const,
  async ([open]) => {
    if (!open) return
    author.value = defaultAuthor()
    const preferences = readPreferences()
    words.value = preferences.words
    topicMeta.value = ui.newTopicPrefill?.topicMeta
    if (ui.newTopicPrefill) {
      topic.value = ui.newTopicPrefill.topic ?? ''
      notes.value = ui.newTopicPrefill.notes ?? ''
    }
    await nextTick()
    topicInput.value?.focus()
  },
  { immediate: true },
)

async function create(): Promise<void> {
  const t = topic.value.trim()
  if (!t) {
    ui.notify('请先填写选题', true)
    return
  }
  if (creating.value) return
  creating.value = true
  try {
    const project = await projects.create({
      topic: t,
      notes: notes.value,
      requirements: {
        words: Number(words.value) || 2000,
        author: author.value,
        style: author.value.style || '有观点、好读、有节奏',
        extra: extra.value,
        ...(topicMeta.value ? { topicMeta: topicMeta.value } : {}),
      },
    })
    ui.closeNewTopic()
    topic.value = ''
    notes.value = ''
    extra.value = ''
    topicMeta.value = undefined
    await router.push({ name: 'workbench', params: { id: project.id } })
  } catch (e) {
    ui.notify(e instanceof Error ? e.message : String(e), true)
  } finally {
    creating.value = false
  }
}
</script>

<template>
  <div
    v-if="ui.newTopicOpen"
    class="modal"
    data-testid="new-topic-modal"
    @click.self="ui.closeNewTopic()"
  >
    <div class="sheet">
      <h3>新建选题</h3>
      <p class="desc">先定下选题和基本要求，之后每一步都可以回来修改。</p>
      <label>选题 <span class="req">*</span></label>
      <input
        ref="topicInput"
        v-model="topic"
        data-testid="topic-input"
        placeholder="例如：国产大模型价格战背后的算力账"
        @keydown.enter.prevent="create"
      />
      <label>补充要求</label>
      <textarea
        v-model="notes"
        data-testid="notes-input"
        rows="3"
        placeholder="想强调的角度、必须覆盖的内容、不要写的内容…"
      ></textarea>
      <AuthorPicker v-model="author" />
      <div class="row">
        <div>
          <label>目标字数</label>
          <input v-model.number="words" data-testid="words-input" type="number" min="500" step="100" />
        </div>
      </div>
      <label>额外偏好（可选）</label>
      <input v-model="extra" placeholder="例如：多用短句，避免形容词堆砌" />
      <div class="sheet-acts">
        <button class="btn" data-testid="cancel-topic" @click="ui.closeNewTopic()">取消</button>
        <button class="btn primary" data-testid="create-project" :disabled="creating" @click="create">
          创建并完善选题
        </button>
      </div>
    </div>
  </div>
</template>

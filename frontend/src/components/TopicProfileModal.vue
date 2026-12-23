<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { saveTopicProfile } from '../api/topics'
import type { TopicProfile } from '../api/topics'
import { useUiStore } from '../stores/ui'

const CONTENT_STYLES = ['热点', '干货', '故事', '情绪', '测评', '观点']

const props = defineProps<{
  open: boolean
  profile: TopicProfile
}>()
const emit = defineEmits<{
  close: []
  saved: [profile: TopicProfile]
}>()

const ui = useUiStore()
const saving = ref(false)

const directionsText = ref('')
const reader = ref('')
const style = ref('热点')
const blacklistText = ref('')
const evergreenText = ref('')
const includeHot = ref(false)
const maxTopics = ref(10)

function parseList(text: string): string[] {
  return text
    .split(/[,，、\n]+/)
    .map((s) => s.trim())
    .filter(Boolean)
}

const directionTags = computed(() => parseList(directionsText.value))

watch(
  () => [props.open, props.profile] as const,
  ([open]) => {
    if (!open) return
    const p = props.profile
    directionsText.value = (p.directions || []).join('\n')
    reader.value = p.target_reader || ''
    style.value = p.content_style || '热点'
    blacklistText.value = (p.blacklist || []).join('\n')
    evergreenText.value = (p.evergreen_topics || []).join('\n')
    includeHot.value = Boolean(p.default_include_hot)
    maxTopics.value = p.max_topics || 10
  },
  { immediate: true },
)

async function save(): Promise<void> {
  if (saving.value) return
  saving.value = true
  try {
    const toSave: TopicProfile = {
      directions: parseList(directionsText.value),
      target_reader: reader.value.trim(),
      content_style: style.value,
      blacklist: parseList(blacklistText.value),
      evergreen_topics: parseList(evergreenText.value),
      default_include_hot: includeHot.value,
      max_topics: Number(maxTopics.value) || 10,
    }
    const res = await saveTopicProfile(toSave)
    emit('saved', res.profile)
    emit('close')
    ui.notify('选题偏好已保存')
  } catch (e) {
    ui.notify(e instanceof Error ? e.message : String(e), true)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div
    v-if="open"
    class="modal"
    data-testid="profile-modal"
    @click.self="emit('close')"
  >
    <div class="sheet">
      <h3>选题偏好</h3>
      <p class="desc">偏好会用于选题打分与过滤，保存在本机，仅自己可见。</p>

      <label>关注领域（逗号或换行分隔）</label>
      <textarea
        v-model="directionsText"
        data-testid="profile-directions"
        rows="2"
        placeholder="例如：AI, 职场, 消费电子"
      ></textarea>
      <div v-if="directionTags.length" class="tags profile-tags" data-testid="profile-tags">
        <span v-for="d in directionTags" :key="d" class="tag">{{ d }}</span>
      </div>

      <label>目标读者</label>
      <input
        v-model="reader"
        data-testid="profile-reader"
        placeholder="例如：关注效率的职场人"
      />

      <label>内容风格</label>
      <select v-model="style" data-testid="profile-style">
        <option v-for="s in CONTENT_STYLES" :key="s" :value="s">{{ s }}</option>
      </select>

      <label>黑名单关键词（逗号或换行分隔）</label>
      <textarea
        v-model="blacklistText"
        data-testid="profile-blacklist"
        rows="2"
        placeholder="例如：明星八卦, 标题党"
      ></textarea>

      <label>常青选题方向（逗号或换行分隔）</label>
      <textarea
        v-model="evergreenText"
        data-testid="profile-evergreen"
        rows="2"
        placeholder="例如：AI 入门教程, 效率工具清单"
      ></textarea>

      <div class="row">
        <div>
          <label>每次推荐数量（1–20）</label>
          <input
            v-model.number="maxTopics"
            data-testid="profile-max-topics"
            type="number"
            min="1"
            max="20"
          />
        </div>
      </div>

      <label class="check-line">
        <input v-model="includeHot" data-testid="profile-include-hot" type="checkbox" />
        默认参考全网热榜
      </label>

      <div class="sheet-acts">
        <button class="btn" data-testid="profile-cancel" @click="emit('close')">取消</button>
        <button
          class="btn primary"
          data-testid="profile-save"
          :disabled="saving"
          @click="save"
        >
          {{ saving ? '正在保存…' : '保存' }}
        </button>
      </div>
    </div>
  </div>
</template>

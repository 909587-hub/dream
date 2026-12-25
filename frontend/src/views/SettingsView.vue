<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  preferences,
  savePreferences,
  type Preferences,
} from '../utils/preferences'
import { useUiStore } from '../stores/ui'
import ModelAdminPanel from '../components/ModelAdminPanel.vue'
import AuthorManager from '../components/AuthorManager.vue'
import { useHealthStore } from '../stores/health'

type TabKey = 'defaults' | 'authors' | 'models' | 'system'

const tabs: { key: TabKey; label: string }[] = [
  { key: 'defaults', label: '创作默认值' },
  { key: 'authors', label: '创作角色' },
  { key: 'models', label: '模型管理' },
  { key: 'system', label: '系统状态' },
]

const health = useHealthStore()
const ui = useUiStore()

const prefs = ref<Preferences>({ ...preferences.value })
const tab = ref<TabKey>('defaults')

watch(tab, (next) => {
  if (next === 'defaults') prefs.value = { ...preferences.value }
})

function saveDefaults(): void {
  // 默认角色只由「创作角色」管理，保存其他默认值时不改动它
  const values: Preferences = { ...prefs.value, author: preferences.value.author }
  try {
    savePreferences(values)
    prefs.value = values
    ui.notify('创作默认值已保存到此浏览器')
  } catch {
    ui.notify('无法保存，请检查浏览器存储权限', true)
  }
}
const data = computed(() => health.data)

onMounted(() => {
  if (!health.data && !health.loading) void health.load()
})
</script>

<template>
  <div class="page settings-page">
    <div class="page-hd">
      <h2>设置</h2>
      <router-link class="btn sm" to="/">← 返回</router-link>
    </div>

    <div class="settings-tabs" role="tablist" aria-label="设置分类">
      <button
        v-for="item in tabs"
        :key="item.key"
        type="button"
        role="tab"
        :class="['settings-tab', { on: tab === item.key }]"
        :aria-selected="tab === item.key"
        :data-testid="`settings-tab-${item.key}`"
        @click="tab = item.key"
      >
        {{ item.label }}
      </button>
    </div>

    <form
      v-if="tab === 'defaults'"
      class="card settings-panel"
      data-testid="settings-defaults"
      @submit.prevent="saveDefaults"
    >
      <h3>创作默认值</h3>
      <p class="desc">保存在此浏览器中，用于新建选题和配图、封面、排版的初始值，不覆盖已有项目。创作角色在「创作角色」里设置。</p>
      <div class="row">
        <div>
          <label>目标字数<input v-model.number="prefs.words" type="number" min="500" step="100" required /></label>
        </div>
        <div>
          <label>排版主题
            <select v-model="prefs.theme">
              <option v-for="theme in data?.themes" :key="theme.key" :value="theme.key">
                {{ theme.label }}
              </option>
            </select>
          </label>
        </div>
        <div>
          <label>封面数量
            <select v-model.number="prefs.count">
              <option v-for="count in 4" :key="count" :value="count">{{ count }} 张</option>
            </select>
          </label>
        </div>
      </div>
      <h4>配图策略</h4>
      <label class="check"><input type="checkbox" v-model="prefs.verify" />视觉审核并自动选图（判断是否合适，增加模型用量）</label>
      <label class="check"><input type="checkbox" v-model="prefs.fallback" />无原图或审核均不合适时自动生成 AI 示意图（增加生图用量）</label>
      <div class="acts">
        <button class="btn primary" type="submit">保存默认值</button>
      </div>
    </form>

    <div v-else-if="tab === 'authors'" class="settings-panel" data-testid="settings-authors">
      <AuthorManager />
    </div>

    <div v-else-if="tab === 'models'" class="settings-panel" data-testid="settings-models">
      <ModelAdminPanel />
    </div>

    <div v-else-if="tab === 'system'" class="settings-panel" data-testid="settings-system">
      <div v-if="health.loading && !data" class="card"><p class="desc">正在检查后端…</p></div>
      <div v-else-if="health.error && !data" class="note err">{{ health.error }}</div>

      <template v-if="data">
        <div class="card">
          <h3>联网搜索</h3>
          <p class="desc">检索链路的配置与实测状态。</p>
          <table class="kv">
            <thead>
              <tr>
                <th>提供方</th>
                <th>状态</th>
                <th>说明</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="s in data.search" :key="s.provider">
                <td>{{ s.label }}（{{ s.provider }}）</td>
                <td>
                  <span v-if="!s.ready" class="st no">✗ 未开通</span>
                  <span v-else-if="s.provider === 'mock' || s.degraded" class="st muted">
                    — 占位兜底
                  </span>
                  <span v-else-if="s.probed" class="st ok">✓ 实测可用</span>
                  <span v-else class="st warn">? 待实测</span>
                </td>
                <td class="desc" style="margin: 0">{{ s.reason || (s.degraded ? '占位兜底' : '') }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="card">
          <h3>排版与封面</h3>
          <p class="desc">当前可用的主题、封面风格与配图参数。</p>
          <details class="settings-more">
            <summary>查看可用项与配图参数</summary>
            <label>排版主题</label>
            <div class="tags">
              <span v-for="t in data.themes" :key="t.key" class="tag">{{ t.label }}（{{ t.key }}）</span>
            </div>
            <label>封面风格</label>
            <div class="tags">
              <span v-for="s in data.coverStyles" :key="s.key" class="tag">
                {{ s.label }}（{{ s.key }}）
              </span>
            </div>
            <label>配图参数</label>
            <div class="brief">
              <div><b>优先原图</b>{{ data.imagePolicy.preferOriginal ? '是' : '否' }}</div>
              <div><b>找不到时回退 AI 生成</b>{{ data.imagePolicy.fallbackToGenerated ? '是' : '否' }}</div>
              <div><b>每节候选数</b>{{ data.imagePolicy.candidatesPerSection }}</div>
              <div><b>最小宽度</b>{{ data.imagePolicy.minWidth }} px</div>
            </div>
          </details>
        </div>
      </template>
    </div>
  </div>
</template>

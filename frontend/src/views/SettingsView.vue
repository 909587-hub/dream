<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { readPreferences, savePreferences } from '../utils/preferences'
import { useUiStore } from '../stores/ui'
import ModelAdminPanel from '../components/ModelAdminPanel.vue'
import AuthorManager from '../components/AuthorManager.vue'
import { useHealthStore } from '../stores/health'

const health = useHealthStore()
const prefs = ref(readPreferences())
const ui = useUiStore()
function saveDefaults(): void {
  try {
    savePreferences(prefs.value)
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
  <div class="page">
    <div class="page-hd">
      <h2>设置</h2>
      <router-link class="btn sm" to="/">← 返回</router-link>
    </div>

    <form class="card" @submit.prevent="saveDefaults">
      <h3>创作默认值</h3>
      <p class="desc">保存在此浏览器中，不覆盖已保存的文章和排版。</p>
      <div class="row">
        <label>目标字数<input v-model.number="prefs.words" type="number" min="500" step="100" required /></label>
        <label>排版主题<select v-model="prefs.theme">
          <option v-for="theme in data?.themes" :key="theme.key" :value="theme.key">{{ theme.label }}</option>
        </select></label>
        <label>封面数量<select v-model.number="prefs.count">
          <option v-for="count in 4" :key="count" :value="count">{{ count }} 张</option>
        </select></label>
      </div>
      <h4>配图策略</h4>
      <label class="check"><input type="checkbox" v-model="prefs.verify" />视觉审核并自动选图（增加模型用量）</label>
      <label>自动选用最低分（70–100）<input v-model.number="prefs.threshold" type="number" min="70" max="100" required /></label>
      <label class="check"><input type="checkbox" v-model="prefs.fallback" />无原图或审核未达选用分数时自动生成 AI 示意图（增加生图用量）</label>
      <button class="btn primary" type="submit">保存默认值</button>
    </form>
    <AuthorManager />
    <ModelAdminPanel />

    <div v-if="health.loading && !data" class="card"><p class="desc">正在检查后端…</p></div>
    <div v-else-if="health.error && !data" class="note err">{{ health.error }}</div>

    <template v-if="data">
      <div class="card">
        <h3>联网搜索</h3>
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
        <label style="margin-top: 0">排版主题</label>
        <div class="tags">
          <span v-for="t in data.themes" :key="t.key" class="tag">{{ t.label }}（{{ t.key }}）</span>
        </div>
        <label>封面风格</label>
        <div class="tags">
          <span v-for="s in data.coverStyles" :key="s.key" class="tag">
            {{ s.label }}（{{ s.key }}）
          </span>
        </div>
        <label>配图策略</label>
        <div class="brief">
          <div>
            <b>优先原图</b>{{ data.imagePolicy.preferOriginal ? '是' : '否' }}
          </div>
          <div>
            <b>找不到时回退 AI 生成</b>{{ data.imagePolicy.fallbackToGenerated ? '是' : '否' }}
          </div>
          <div><b>每节候选数</b>{{ data.imagePolicy.candidatesPerSection }}</div>
          <div><b>最小宽度</b>{{ data.imagePolicy.minWidth }} px</div>
        </div>
      </div>
    </template>
  </div>
</template>

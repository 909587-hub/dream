<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useHealthStore } from '../stores/health'

const health = useHealthStore()
const data = computed(() => health.data)

onMounted(() => {
  if (!health.data && !health.loading) void health.load()
})
</script>

<template>
  <div class="page">
    <div class="page-hd">
      <h2>模型与服务</h2>
      <router-link class="btn sm" to="/">← 返回</router-link>
    </div>

    <div v-if="health.loading && !data" class="card"><p class="desc">正在检查后端…</p></div>
    <div v-else-if="health.error && !data" class="note err">{{ health.error }}</div>

    <template v-if="data">
      <div class="card">
        <h3>模型角色</h3>
        <p class="desc">
          配置在 <code>config/models.json</code>。密钥通过环境变量提供，这里只显示是否就绪。
        </p>
        <table class="kv">
          <thead>
            <tr>
              <th>角色</th>
              <th>提供方</th>
              <th>模型</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in data.roles" :key="r.role">
              <td>{{ r.label || r.role }}</td>
              <td>{{ r.provider }}</td>
              <td>{{ r.model }}</td>
              <td>
                <span :class="['st', r.ready ? 'ok' : 'no']">{{ r.ready ? '✓ 就绪' : '✗ 未就绪' }}</span>
                <div v-if="!r.ready && r.reason" class="desc" style="margin: 0">{{ r.reason }}</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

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
                <span :class="['st', s.ready ? (s.probed ? 'ok' : 'warn') : 'no']">
                  {{ s.ready ? (s.probed ? '✓ 实测可用' : '? 待实测') : '✗ 未开通' }}
                </span>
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

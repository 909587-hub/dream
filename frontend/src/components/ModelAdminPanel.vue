<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import {
  deleteModelProvider,
  getModels,
  saveModelProvider,
  testModelProvider,
  updateModelRole,
} from '../api/models'
import { useHealthStore } from '../stores/health'
import { useUiStore } from '../stores/ui'
import type {
  ModelProviderView,
  ModelsView,
  ModelUpdateResponse,
} from '../types/models'

interface ProviderForm {
  label: string
  kind: string
  baseUrl: string
  apiKey: string
}

interface ResultState {
  cls: '' | 'ok' | 'err'
  text: string
}

const health = useHealthStore()
const ui = useUiStore()

const view = ref<ModelsView | null>(null)
const loading = ref(false)
const loadError = ref('')
const roleDrafts = reactive<Record<string, { provider: string; model: string }>>({})
const forms = reactive<Record<string, ProviderForm>>({})
const results = reactive<Record<string, ResultState>>({})
const modelCache = reactive<Record<string, string[]>>({})
const savingRole = ref('')
const savingProvider = ref('')
const testing = ref('')
const deleting = ref('')
const adding = ref(false)
const newProv = reactive({ name: '', label: '', kind: 'openai', baseUrl: '', apiKey: '' })

const providerList = computed<ModelProviderView[]>(() =>
  view.value ? Object.values(view.value.providers) : [],
)

function errMsg(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

function sync(next: ModelsView): void {
  for (const name of Object.keys(roleDrafts)) {
    if (!next.roles.some((r) => r.name === name)) delete roleDrafts[name]
  }
  for (const r of next.roles) {
    roleDrafts[r.name] = { provider: r.provider, model: r.model }
  }
  for (const name of Object.keys(forms)) {
    if (!next.providers[name]) delete forms[name]
  }
  for (const [name, p] of Object.entries(next.providers)) {
    forms[name] = { label: p.label, kind: p.kind, baseUrl: p.baseUrl, apiKey: '' }
  }
  view.value = next
}

function apply(res: ModelUpdateResponse): void {
  sync(res.models)
  health.applyRoles(res.roles)
}

async function load(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    sync(await getModels())
  } catch (e) {
    loadError.value = `读取模型配置失败：${errMsg(e)}`
  } finally {
    loading.value = false
  }
}

function modelOptions(provider: string): string[] {
  return modelCache[provider] || []
}

function keyStatus(p: ModelProviderView): string {
  if (p.apiKeySet) {
    return p.apiKeySource === 'env'
      ? `密钥来自环境变量 ${p.apiKeyEnv}`
      : '密钥写在本仓库配置文件里（建议重新填入，迁移到 .env）'
  }
  return '尚未配置密钥'
}

function usedBy(name: string): string[] {
  return (view.value?.roles || []).filter((r) => r.provider === name).map((r) => r.label || r.name)
}

async function saveRole(name: string): Promise<void> {
  const draft = roleDrafts[name]
  if (!draft || savingRole.value) return
  savingRole.value = name
  try {
    const model = draft.model.trim()
    const res = await updateModelRole(name, { provider: draft.provider, model })
    const label = res.models.roles.find((r) => r.name === name)?.label || name
    apply(res)
    ui.notify(`已切换 ${label}：${draft.provider} / ${model}`)
  } catch (e) {
    ui.notify(errMsg(e), true)
  } finally {
    savingRole.value = ''
  }
}

async function saveProvider(name: string): Promise<void> {
  const form = forms[name]
  if (!form || savingProvider.value) return
  savingProvider.value = name
  try {
    const res = await saveModelProvider(name, {
      label: form.label.trim(),
      kind: form.kind,
      baseUrl: form.baseUrl.trim(),
      apiKey: form.apiKey.trim(),
    })
    apply(res)
    ui.notify(`已保存供应商 ${name}`)
  } catch (e) {
    ui.notify(errMsg(e), true)
  } finally {
    savingProvider.value = ''
  }
}

async function testProvider(name: string): Promise<void> {
  if (testing.value) return
  testing.value = name
  results[name] = { cls: '', text: '正在连接…' }
  try {
    const res = await testModelProvider(name)
    if (res.ok) {
      if (res.models?.length) modelCache[name] = res.models
      const count = res.count ?? res.models?.length ?? 0
      const sample = res.models?.length ? `（如 ${res.models.slice(0, 3).join('、')}）` : ''
      results[name] = { cls: 'ok', text: `连接正常，返回 ${count} 个模型${sample}` }
    } else {
      results[name] = { cls: 'err', text: `连接失败：${res.error || '未知错误'}` }
    }
  } catch (e) {
    results[name] = { cls: 'err', text: `连接失败：${errMsg(e)}` }
  } finally {
    testing.value = ''
  }
}

async function removeProvider(p: ModelProviderView): Promise<void> {
  if (deleting.value) return
  if (!window.confirm(`确定删除供应商「${p.label}」？`)) return
  deleting.value = p.name
  try {
    const res = await deleteModelProvider(p.name)
    delete modelCache[p.name]
    delete results[p.name]
    apply(res)
    ui.notify(`已删除供应商 ${p.name}`)
  } catch (e) {
    ui.notify(errMsg(e), true)
  } finally {
    deleting.value = ''
  }
}

async function addProvider(): Promise<void> {
  const name = newProv.name.trim().toLowerCase()
  if (!name) {
    ui.notify('请填写供应商标识', true)
    return
  }
  if (adding.value) return
  adding.value = true
  try {
    const res = await saveModelProvider(name, {
      label: newProv.label.trim(),
      kind: newProv.kind,
      baseUrl: newProv.baseUrl.trim(),
      apiKey: newProv.apiKey.trim(),
    })
    newProv.name = ''
    newProv.label = ''
    newProv.kind = 'openai'
    newProv.baseUrl = ''
    newProv.apiKey = ''
    apply(res)
    ui.notify('已添加供应商')
  } catch (e) {
    ui.notify(errMsg(e), true)
  } finally {
    adding.value = false
  }
}

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="card" data-testid="model-admin">
    <h3>模型管理</h3>
    <p class="desc">
      每个角色可以单独选择供应商和模型；密钥只写进 <code>.env</code>，不会保存到配置文件，也不会回显。
    </p>

    <div v-if="loading && !view" class="desc">正在读取模型配置…</div>
    <div v-else-if="loadError" class="note err" data-testid="model-load-error">{{ loadError }}</div>

    <template v-if="view">
      <div class="mm-h">角色 → 供应商 / 模型</div>
      <div
        v-for="r in view.roles"
        :key="r.name"
        class="mm-role"
        :title="r.reason || ''"
        :data-testid="`role-row-${r.name}`"
      >
        <div class="mm-rl">
          <b>{{ r.label }}</b>
          <span class="mm-rk">{{ r.name }}{{ r.api ? ` · ${r.api}` : '' }}</span>
        </div>
        <select
          v-model="roleDrafts[r.name]!.provider"
          class="mm-prov"
          :data-testid="`role-provider-${r.name}`"
        >
          <option v-for="p in providerList" :key="p.name" :value="p.name">
            {{ p.label }}（{{ p.name }}）
          </option>
        </select>
        <input
          v-model="roleDrafts[r.name]!.model"
          :list="`mm-dl-${r.name}`"
          placeholder="模型 ID"
          :data-testid="`role-model-${r.name}`"
        />
        <datalist :id="`mm-dl-${r.name}`">
          <option v-for="m in modelOptions(roleDrafts[r.name]!.provider)" :key="m" :value="m" />
        </datalist>
        <span :class="['st', r.ready ? 'ok' : 'no', 'mm-st']">{{ r.ready ? '✓' : '✗' }}</span>
        <button
          class="btn sm"
          :disabled="savingRole === r.name"
          :data-testid="`role-save-${r.name}`"
          @click="saveRole(r.name)"
        >
          保存
        </button>
      </div>

      <div class="mm-h">供应商</div>
      <div
        v-for="p in providerList"
        :key="p.name"
        class="mm-pc"
        :data-testid="`provider-card-${p.name}`"
      >
        <div class="mm-pc-hd">
          <b>{{ p.label }}</b>
          <span class="mm-rk">{{ p.name }}</span>
          <span :class="['mm-key', p.apiKeySet ? 'ok' : 'no']">{{ keyStatus(p) }}</span>
        </div>
        <div class="mm-grid">
          <label>
            显示名称
            <input v-model="forms[p.name]!.label" :data-testid="`provider-label-${p.name}`" />
          </label>
          <label>
            接口类型
            <select v-model="forms[p.name]!.kind" :data-testid="`provider-kind-${p.name}`">
              <option v-for="k in view.kinds" :key="k" :value="k">
                {{ k === 'anthropic' ? 'anthropic（Messages API）' : 'openai（OpenAI 兼容）' }}
              </option>
            </select>
          </label>
          <label class="wide">
            Base URL
            <input
              v-model="forms[p.name]!.baseUrl"
              placeholder="https://…/v1"
              :data-testid="`provider-url-${p.name}`"
            />
          </label>
          <label class="wide">
            API Key
            <input
              v-model="forms[p.name]!.apiKey"
              type="password"
              autocomplete="off"
              :placeholder="p.apiKeySet ? '已配置，留空保持不变' : '粘贴 API Key（写入 .env）'"
              :data-testid="`provider-key-${p.name}`"
            />
          </label>
        </div>
        <div class="mm-acts">
          <button
            class="btn sm primary"
            :disabled="savingProvider === p.name"
            :data-testid="`provider-save-${p.name}`"
            @click="saveProvider(p.name)"
          >
            保存
          </button>
          <button
            class="btn sm"
            :disabled="testing === p.name"
            :data-testid="`provider-test-${p.name}`"
            @click="testProvider(p.name)"
          >
            测试连接
          </button>
          <span class="spacer"></span>
          <button
            class="btn sm danger"
            :disabled="deleting === p.name || usedBy(p.name).length > 0"
            :title="
              usedBy(p.name).length
                ? `被 ${usedBy(p.name).join('、')} 使用中，先切换角色再删除`
                : ''
            "
            :data-testid="`provider-delete-${p.name}`"
            @click="removeProvider(p)"
          >
            删除
          </button>
        </div>
        <div
          :class="['mm-res', results[p.name]?.cls || '']"
          :data-testid="`provider-result-${p.name}`"
        >
          {{ results[p.name]?.text || '' }}
        </div>
      </div>

      <div class="mm-pc mm-new" data-testid="add-provider-card">
        <div class="mm-pc-hd"><b>新增供应商</b></div>
        <div class="mm-grid">
          <label>
            标识
            <input v-model="newProv.name" placeholder="如 deepseek" data-testid="new-provider-name" />
          </label>
          <label>
            显示名称
            <input v-model="newProv.label" placeholder="显示名称" data-testid="new-provider-label" />
          </label>
          <label>
            接口类型
            <select v-model="newProv.kind" data-testid="new-provider-kind">
              <option v-for="k in view.kinds" :key="k" :value="k">
                {{ k === 'anthropic' ? 'anthropic' : 'openai' }}
              </option>
            </select>
          </label>
          <label class="wide">
            Base URL
            <input
              v-model="newProv.baseUrl"
              placeholder="https://api.example.com/v1"
              data-testid="new-provider-url"
            />
          </label>
          <label class="wide">
            API Key
            <input
              v-model="newProv.apiKey"
              type="password"
              autocomplete="off"
              placeholder="API Key（写入 .env）"
              data-testid="new-provider-key"
            />
          </label>
        </div>
        <div class="mm-acts">
          <button
            class="btn sm primary"
            :disabled="adding"
            data-testid="add-provider"
            @click="addProvider"
          >
            添加供应商
          </button>
        </div>
      </div>
    </template>
  </div>
</template>

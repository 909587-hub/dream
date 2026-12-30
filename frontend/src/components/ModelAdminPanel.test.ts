// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as modelsApi from '../api/models'
import { useHealthStore } from '../stores/health'
import { useUiStore } from '../stores/ui'
import type { ModelsView, ModelUpdateResponse } from '../types/models'
import type { RoleStatus } from '../types/health'
import ModelAdminPanel from './ModelAdminPanel.vue'

vi.mock('../api/models', () => ({
  getModels: vi.fn(),
  updateModelRole: vi.fn(),
  saveModelProvider: vi.fn(),
  deleteModelProvider: vi.fn(),
  testModelProvider: vi.fn(),
}))

function makeView(): ModelsView {
  return {
    roles: [
      {
        name: 'research',
        label: '资料搜集',
        provider: 'ark',
        model: 'm-research',
        api: 'responses',
        temperature: null,
        maxOutputTokens: 8000,
        ready: true,
        reason: '',
      },
      {
        name: 'writer',
        label: '正文写作',
        provider: 'ark',
        model: 'm-writer',
        api: 'chat',
        temperature: 0.7,
        maxOutputTokens: null,
        ready: true,
        reason: '',
      },
      {
        name: 'vision',
        label: '配图审核',
        provider: 'claude',
        model: 'm-vision',
        api: 'chat',
        temperature: null,
        maxOutputTokens: null,
        ready: false,
        reason: '缺少环境变量 CLAUDE_TEST_KEY',
      },
    ],
    providers: {
      ark: {
        name: 'ark',
        label: '火山方舟',
        kind: 'openai',
        baseUrl: 'https://ark.test/api/v3',
        apiKeyEnv: 'ARK_API_KEY',
        apiKeySet: true,
        apiKeySource: 'env',
      },
      claude: {
        name: 'claude',
        label: 'Claude',
        kind: 'anthropic',
        baseUrl: 'https://claude.test',
        apiKeyEnv: 'CLAUDE_TEST_KEY',
        apiKeySet: false,
        apiKeySource: '',
      },
      deepseek: {
        name: 'deepseek',
        label: 'DeepSeek',
        kind: 'openai',
        baseUrl: 'https://api.deepseek.com/v1',
        apiKeyEnv: 'PROVIDER_DEEPSEEK_API_KEY',
        apiKeySet: false,
        apiKeySource: '',
      },
    },
    kinds: ['openai', 'anthropic'],
    apis: ['chat', 'responses', 'images', 'messages'],
  }
}

function makeRoles(): RoleStatus[] {
  return [
    {
      role: 'research',
      label: '资料搜集',
      provider: 'ark',
      model: 'm-research',
      ready: true,
      reason: '',
    },
    {
      role: 'writer',
      label: '正文写作',
      provider: 'claude',
      model: 'claude-x',
      ready: false,
      reason: '缺少环境变量 CLAUDE_TEST_KEY',
    },
  ]
}

function updateResponse(models: ModelsView = makeView()): ModelUpdateResponse {
  return { models, roles: makeRoles() }
}

async function setup() {
  const pinia = createPinia()
  setActivePinia(pinia)
  const health = useHealthStore()
  health.data = {
    roles: [
      { role: 'research', label: '资料搜集', provider: 'ark', model: 'm-research', ready: true, reason: '' },
    ],
    search: [],
    themes: [],
    coverStyles: [],
  coverFonts: [],
    imagePolicy: {
      preferOriginal: true,
      fallbackToGenerated: true,
      candidatesPerSection: 3,
      minWidth: 480,
      trustedDomainHint: [],
    },
  }
  vi.mocked(modelsApi.getModels).mockResolvedValue(makeView())
  const w = mount(ModelAdminPanel, { global: { plugins: [pinia] } })
  await flushPromises()
  const ui = useUiStore()
  return { w, health, ui }
}

describe('ModelAdminPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('loads roles and providers without showing secrets', async () => {
    const { w } = await setup()
    expect(modelsApi.getModels).toHaveBeenCalled()
    expect(w.get('[data-testid="role-row-research"]').text()).toContain('资料搜集')
    expect(w.get('[data-testid="role-row-research"]').text()).toContain('research · responses')
    expect(
      (w.get('[data-testid="role-model-research"]').element as HTMLInputElement).value,
    ).toBe('m-research')
    expect(
      (w.get('[data-testid="role-provider-research"]').element as HTMLSelectElement).value,
    ).toBe('ark')
    expect(w.get('[data-testid="role-model-vision"]').element).toHaveProperty(
      'value',
      'm-vision',
    )
    expect(w.findAll('.mm-role')).toHaveLength(3)
    expect(w.findAll('.mm-pc:not(.mm-new)')).toHaveLength(3)
    expect(w.get('[data-testid="provider-card-ark"]').text()).toContain(
      '密钥来自环境变量 ARK_API_KEY',
    )
    expect(w.get('[data-testid="provider-card-claude"]').text()).toContain('尚未配置密钥')
    // 被角色占用的供应商不能删除；未占用的可以
    expect(
      (w.get('[data-testid="provider-delete-ark"]').element as HTMLButtonElement).disabled,
    ).toBe(true)
    expect(
      (w.get('[data-testid="provider-delete-claude"]').element as HTMLButtonElement).disabled,
    ).toBe(true)
    expect(
      (w.get('[data-testid="provider-delete-deepseek"]').element as HTMLButtonElement).disabled,
    ).toBe(false)
    expect(w.get('[data-testid="provider-key-ark"]').attributes('placeholder')).toContain(
      '已配置，留空保持不变',
    )
  })

  it('saves role provider/model and updates the health store', async () => {
    const { w, health, ui } = await setup()
    vi.mocked(modelsApi.updateModelRole).mockResolvedValue(updateResponse())
    await w.get('[data-testid="role-provider-writer"]').setValue('claude')
    await w.get('[data-testid="role-model-writer"]').setValue('  claude-x  ')
    await w.get('[data-testid="role-save-writer"]').trigger('click')
    await flushPromises()
    expect(modelsApi.updateModelRole).toHaveBeenCalledWith('writer', {
      provider: 'claude',
      model: 'claude-x',
    })
    expect(ui.toast?.message).toBe('已切换 正文写作：claude / claude-x')
    expect(ui.toast?.isErr).toBe(false)
    expect(health.data?.roles[1]?.provider).toBe('claude')
    expect(health.data?.roles[1]?.model).toBe('claude-x')
  })

  it('shows an error toast when saving a role fails', async () => {
    const { w, ui } = await setup()
    vi.mocked(modelsApi.updateModelRole).mockRejectedValue(new Error('模型名不能为空'))
    await w.get('[data-testid="role-model-writer"]').setValue('')
    await w.get('[data-testid="role-save-writer"]').trigger('click')
    await flushPromises()
    expect(ui.toast?.message).toBe('模型名不能为空')
    expect(ui.toast?.isErr).toBe(true)
  })

  it('saves provider label/baseUrl/apiKey and clears the key input', async () => {
    const { w, ui } = await setup()
    vi.mocked(modelsApi.saveModelProvider).mockResolvedValue(updateResponse())
    await w.get('[data-testid="provider-label-ark"]').setValue(' 方舟二号 ')
    await w.get('[data-testid="provider-url-ark"]').setValue(' https://ark2.test/v1 ')
    await w.get('[data-testid="provider-key-ark"]').setValue(' sk-new ')
    await w.get('[data-testid="provider-save-ark"]').trigger('click')
    await flushPromises()
    expect(modelsApi.saveModelProvider).toHaveBeenCalledWith('ark', {
      label: '方舟二号',
      kind: 'openai',
      baseUrl: 'https://ark2.test/v1',
      apiKey: 'sk-new',
    })
    expect(ui.toast?.message).toBe('已保存供应商 ark')
    expect((w.get('[data-testid="provider-key-ark"]').element as HTMLInputElement).value).toBe('')
  })

  it('tests provider connectivity and caches returned models for the datalist', async () => {
    const { w } = await setup()
    vi.mocked(modelsApi.testModelProvider).mockResolvedValue({
      ok: true,
      status: 200,
      count: 3,
      models: ['m1', 'm2', 'm3'],
    })
    await w.get('[data-testid="provider-test-ark"]').trigger('click')
    await flushPromises()
    expect(modelsApi.testModelProvider).toHaveBeenCalledWith('ark')
    const res = w.get('[data-testid="provider-result-ark"]')
    expect(res.classes()).toContain('ok')
    expect(res.text()).toBe('连接正常，返回 3 个模型（如 m1、m2、m3）')
    // 切到 ark 后模型 datalist 有候选
    const options = w.findAll('#mm-dl-research option').map((o) => o.attributes('value'))
    expect(options).toEqual(['m1', 'm2', 'm3'])
  })

  it('shows provider test failures', async () => {
    const { w } = await setup()
    vi.mocked(modelsApi.testModelProvider).mockResolvedValue({
      ok: false,
      error: '缺少密钥（环境变量 CLAUDE_TEST_KEY）',
    })
    await w.get('[data-testid="provider-test-claude"]').trigger('click')
    await flushPromises()
    const res = w.get('[data-testid="provider-result-claude"]')
    expect(res.classes()).toContain('err')
    expect(res.text()).toBe('连接失败：缺少密钥（环境变量 CLAUDE_TEST_KEY）')

    vi.mocked(modelsApi.testModelProvider).mockRejectedValue(new Error('网络断了'))
    await w.get('[data-testid="provider-test-claude"]').trigger('click')
    await flushPromises()
    expect(w.get('[data-testid="provider-result-claude"]').text()).toBe('连接失败：网络断了')
  })

  it('deletes an unused provider after confirmation', async () => {
    const { w, ui } = await setup()
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const next = makeView()
    delete next.providers.deepseek
    vi.mocked(modelsApi.deleteModelProvider).mockResolvedValue(updateResponse(next))
    await w.get('[data-testid="provider-delete-deepseek"]').trigger('click')
    await flushPromises()
    expect(confirmSpy).toHaveBeenCalledWith('确定删除供应商「DeepSeek」？')
    expect(modelsApi.deleteModelProvider).toHaveBeenCalledWith('deepseek')
    expect(w.find('[data-testid="provider-card-deepseek"]').exists()).toBe(false)
    expect(ui.toast?.message).toBe('已删除供应商 deepseek')
  })

  it('does not delete when confirmation is dismissed', async () => {
    const { w } = await setup()
    vi.spyOn(window, 'confirm').mockReturnValue(false)
    await w.get('[data-testid="provider-delete-deepseek"]').trigger('click')
    await flushPromises()
    expect(modelsApi.deleteModelProvider).not.toHaveBeenCalled()
  })

  it('adds a new provider and validates the name', async () => {
    const { w, ui } = await setup()
    await w.get('[data-testid="add-provider"]').trigger('click')
    expect(modelsApi.saveModelProvider).not.toHaveBeenCalled()
    expect(ui.toast?.message).toBe('请填写供应商标识')
    expect(ui.toast?.isErr).toBe(true)

    const next = makeView()
    next.providers.moonshot = {
      name: 'moonshot',
      label: 'Moonshot',
      kind: 'openai',
      baseUrl: 'https://api.moonshot.cn/v1',
      apiKeyEnv: 'PROVIDER_MOONSHOT_API_KEY',
      apiKeySet: true,
      apiKeySource: 'env',
    }
    vi.mocked(modelsApi.saveModelProvider).mockResolvedValue(updateResponse(next))
    await w.get('[data-testid="new-provider-name"]').setValue(' Moonshot ')
    await w.get('[data-testid="new-provider-label"]').setValue('Moonshot')
    await w.get('[data-testid="new-provider-url"]').setValue('https://api.moonshot.cn/v1')
    await w.get('[data-testid="new-provider-key"]').setValue('sk-ms')
    await w.get('[data-testid="add-provider"]').trigger('click')
    await flushPromises()
    expect(modelsApi.saveModelProvider).toHaveBeenCalledWith('moonshot', {
      label: 'Moonshot',
      kind: 'openai',
      baseUrl: 'https://api.moonshot.cn/v1',
      apiKey: 'sk-ms',
    })
    expect(w.find('[data-testid="provider-card-moonshot"]').exists()).toBe(true)
    expect(ui.toast?.message).toBe('已添加供应商')
    expect((w.get('[data-testid="new-provider-name"]').element as HTMLInputElement).value).toBe('')
  })

  it('shows the load error', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    vi.mocked(modelsApi.getModels).mockRejectedValue(new Error('配置文件损坏'))
    const w = mount(ModelAdminPanel, { global: { plugins: [pinia] } })
    await flushPromises()
    expect(w.get('[data-testid="model-load-error"]').text()).toBe('读取模型配置失败：配置文件损坏')
  })
})

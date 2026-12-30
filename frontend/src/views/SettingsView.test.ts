// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as modelsApi from '../api/models'
import { useHealthStore } from '../stores/health'
import { defaultAuthor } from '../utils/authors'
import { defaults, savePreferences } from '../utils/preferences'
import type { HealthResponse } from '../types/health'
import type { ModelsView } from '../types/models'
import SettingsView from './SettingsView.vue'

vi.mock('../api/models', () => ({
  getModels: vi.fn(),
  updateModelRole: vi.fn(),
  saveModelProvider: vi.fn(),
  deleteModelProvider: vi.fn(),
  testModelProvider: vi.fn(),
}))

function healthData(): HealthResponse {
  return {
    roles: [],
    search: [
      {
        provider: 'mock',
        label: '占位搜索',
        ready: true,
        probed: false,
        degraded: true,
        reason: '未配置搜索密钥',
      },
    ],
    themes: [{ key: 'clean', label: '清爽' }],
    coverStyles: [{ key: 'editorial', label: '杂志插画' }],
  coverFonts: [{ key: 'auto', label: '自动匹配风格' }],
    imagePolicy: {
      preferOriginal: true,
      fallbackToGenerated: true,
      candidatesPerSection: 6,
      minWidth: 480,
      trustedDomainHint: [],
    },
  }
}

function modelsView(): ModelsView {
  return { roles: [], providers: {}, kinds: ['openai'], apis: ['chat'] }
}

async function setup() {
  const pinia = createPinia()
  setActivePinia(pinia)
  const health = useHealthStore()
  health.data = healthData()
  vi.mocked(modelsApi.getModels).mockResolvedValue(modelsView())
  const w = mount(SettingsView, {
    global: { plugins: [pinia], stubs: { RouterLink: true } },
  })
  await flushPromises()
  return { w }
}

describe('SettingsView', () => {
  beforeEach(() => {
    localStorage.clear()
    savePreferences({ ...defaults })
    vi.clearAllMocks()
  })

  it('shows one section at a time instead of stacking every settings panel', async () => {
    const { w } = await setup()
    expect(w.find('[data-testid="settings-defaults"]').exists()).toBe(true)
    expect(w.find('[data-testid="settings-authors"]').exists()).toBe(false)
    expect(w.find('[data-testid="settings-models"]').exists()).toBe(false)
    expect(w.find('[data-testid="settings-system"]').exists()).toBe(false)

    await w.get('[data-testid="settings-tab-authors"]').trigger('click')
    expect(w.find('[data-testid="settings-defaults"]').exists()).toBe(false)
    expect(w.get('[data-testid="settings-authors"]').text()).toContain('创作角色')

    await w.get('[data-testid="settings-tab-models"]').trigger('click')
    await flushPromises()
    expect(modelsApi.getModels).toHaveBeenCalled()
    expect(w.find('[data-testid="model-admin"]').exists()).toBe(true)

    await w.get('[data-testid="settings-tab-system"]').trigger('click')
    expect(w.get('[data-testid="settings-system"]').text()).toContain('占位搜索')
  })

  it('does not offer role selection in creation defaults', async () => {
    const { w } = await setup()
    const defaults = w.get('[data-testid="settings-defaults"]')
    expect(defaults.find('[data-testid="default-author"]').exists()).toBe(false)
    expect(defaults.text()).not.toContain('默认角色')
    expect(defaults.text()).toContain('创作角色')
  })

  it('saves creation defaults without changing the role chosen in the role manager', async () => {
    const { w } = await setup()
    await w.get('[data-testid="settings-tab-authors"]').trigger('click')
    const radios = w.findAll('input[type="radio"]')
    ;(radios[1]!.element as HTMLInputElement).checked = true
    await radios[1]!.trigger('change')

    await w.get('[data-testid="settings-tab-defaults"]').trigger('click')
    await w.get('input[type="number"]').setValue('3000')
    await w.get('form').trigger('submit')
    const saved = JSON.parse(localStorage.getItem('dream.preferences.v1') || '{}')
    expect(saved.words).toBe(3000)
    expect(saved.author).toBe('科技记者')
    expect(defaultAuthor().name).toBe('科技记者')
  })

  it('shows the default role selected in the role manager', async () => {
    const { w } = await setup()
    await w.get('[data-testid="settings-tab-authors"]').trigger('click')

    const radios = w.findAll('input[type="radio"]')
    expect((radios[0]!.element as HTMLInputElement).checked).toBe(true)
    expect(w.get('[data-testid="role-row-0"]').classes()).toContain('on')

    ;(radios[1]!.element as HTMLInputElement).checked = true
    await radios[1]!.trigger('change')
    await w.vm.$nextTick()
    expect(w.get('[data-testid="role-row-1"]').classes()).toContain('on')
    expect(w.get('[data-testid="role-row-0"]').classes()).not.toContain('on')
    expect(defaultAuthor().name).toBe('科技记者')
  })
})

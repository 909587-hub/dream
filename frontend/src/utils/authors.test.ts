// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { authors, defaultAuthor, emptyAuthor, saveAuthors } from './authors'
import { defaults, savePreferences } from './preferences'

describe('author presets', () => {
  beforeEach(() => {
    localStorage.clear()
    savePreferences({ ...defaults })
  })

  it('includes the 阑夕 observation-style preset with samples', () => {
    const preset = authors.value.find((item) => item.name === '阑夕（科技观察）')
    expect(preset).toBeTruthy()
    expect(preset?.style).toContain('观察体')
    expect(preset?.samples).toContain('传播学样本')
    expect(preset?.samples).toContain('广告公司想赚钱')
  })

  it('includes the 阮一峰 plain-spoken preset with samples', () => {
    const preset = authors.value.find((item) => item.name === '阮一峰')
    expect(preset).toBeTruthy()
    expect(preset?.style).toContain('平实')
    expect(preset?.habits).toContain('事实')
    expect(preset?.avoid).toContain('空泛套话')
    expect(preset?.samples).toContain('B计划')
  })

  it('includes the 廖雪峰 tutorial-style preset with samples', () => {
    const preset = authors.value.find((item) => item.name === '廖雪峰')
    expect(preset).toBeTruthy()
    expect(preset?.style).toContain('教程体')
    expect(preset?.habits).toContain('设问')
    expect(preset?.avoid).toContain('API 手册')
    expect(preset?.samples).toContain('简单粗暴的回答')
  })

  it('adds newly shipped presets to an existing saved role list without overwriting edits', async () => {
    localStorage.setItem(
      'dream.authors.v1',
      JSON.stringify([{ ...emptyAuthor, name: '我的角色', style: '自定义风格' }]),
    )
    vi.resetModules()
    const mod = await import('./authors')
    const names = mod.authors.value.map((item) => item.name)
    expect(names[0]).toBe('我的角色')
    expect(names).toContain('阮一峰')
    expect(mod.authors.value.find((item) => item.name === '我的角色')?.style).toBe('自定义风格')
    const saved = JSON.parse(localStorage.getItem('dream.authors.v1') || '[]')
    expect(saved.some((item: { name: string }) => item.name === '阮一峰')).toBe(true)
  })

  it('persists edited authors with samples', () => {
    const edited = authors.value.map((item, index) =>
      index === 0 ? { ...item, samples: '一段文风样例' } : item,
    )
    saveAuthors(edited)
    const saved = JSON.parse(localStorage.getItem('dream.authors.v1') || '[]')
    expect(saved[0].samples).toBe('一段文风样例')
  })

  it('uses the default role selected in preferences and falls back to the first role', () => {
    savePreferences({ ...defaults, author: '科技记者' })
    expect(defaultAuthor().name).toBe('科技记者')

    savePreferences({ ...defaults, author: '' })
    expect(defaultAuthor().name).toBe(authors.value[0]?.name)

    savePreferences({ ...defaults, author: '不存在的角色' })
    expect(defaultAuthor().name).toBe(authors.value[0]?.name)
  })
})

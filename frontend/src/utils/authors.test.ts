// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from 'vitest'
import { authors, saveAuthors } from './authors'

describe('author presets', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('includes the 阑夕 observation-style preset with samples', () => {
    const preset = authors.value.find((item) => item.name === '阑夕（科技观察）')
    expect(preset).toBeTruthy()
    expect(preset?.style).toContain('观察体')
    expect(preset?.samples).toContain('传播学样本')
    expect(preset?.samples).toContain('广告公司想赚钱')
  })

  it('persists edited authors with samples', () => {
    const edited = authors.value.map((item, index) =>
      index === 0 ? { ...item, samples: '一段文风样例' } : item,
    )
    saveAuthors(edited)
    const saved = JSON.parse(localStorage.getItem('dream.authors.v1') || '[]')
    expect(saved[0].samples).toBe('一段文风样例')
  })
})

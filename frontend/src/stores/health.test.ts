import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { HealthResponse } from '../types/health'
import { useHealthStore } from './health'

const sample: HealthResponse = {
  roles: [
    { role: 'writer', label: '正文写作', provider: 'ark', model: 'm', ready: true, reason: '' },
  ],
  search: [{ provider: 'mock', label: '离线占位', ready: true, probed: true, degraded: true }],
  themes: [{ key: 'clean', label: '简洁白' }],
  coverStyles: [{ key: 'photo', label: '写实摄影' }],
  coverFonts: [{ key: 'auto', label: '自动匹配风格' }],
  imagePolicy: {
    preferOriginal: true,
    fallbackToGenerated: true,
    candidatesPerSection: 6,
    minWidth: 480,
    trustedDomainHint: [],
  },
}

describe('health store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.unstubAllGlobals()
  })

  it('loads health data', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify(sample), { status: 200 })),
    )
    const store = useHealthStore()
    await store.load()
    expect(store.error).toBe('')
    expect(store.loading).toBe(false)
    expect(store.data?.roles[0]?.role).toBe('writer')
  })

  it('surfaces api error message', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(JSON.stringify({ error: { message: '后端开小差了' } }), { status: 500 }),
      ),
    )
    const store = useHealthStore()
    await store.load()
    expect(store.data).toBeNull()
    expect(store.error).toBe('后端开小差了')
    expect(store.loading).toBe(false)
  })
})

// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as client from '../api/client'
import { useProjectsStore } from '../stores/projects'
import { defaults, savePreferences } from '../utils/preferences'
import type { Project } from '../types/project'
import StepTopic from './StepTopic.vue'

vi.mock('../api/client', () => ({ apiSend: vi.fn() }))

function makeProject(): Project {
  return {
    id: 'p1',
    topic: '选题',
    notes: '',
    requirements: {
      words: 2000,
      extra: '',
      author: { name: '旧角色', background: '', style: '旧风格', audience: '', habits: '', avoid: '', prompt: '', samples: '' },
      brief: { theme: '已确认主题' },
    },
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
    step: 0,
    research: null,
    outline: null,
    article: null,
    illustrations: null,
    layout: null,
    cover: null,
  }
}

describe('StepTopic', () => {
  beforeEach(() => {
    localStorage.clear()
    savePreferences({ ...defaults, author: '科技记者' })
    vi.clearAllMocks()
  })

  it('uses the default role from settings without showing a role picker', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const projects = useProjectsStore()
    const project = makeProject()
    projects.current = project
    const updateMeta = vi.spyOn(projects, 'updateMeta').mockResolvedValue(project)
    const w = mount(StepTopic, { props: { project }, global: { plugins: [pinia] } })

    expect(w.find('[data-testid="author-picker"]').exists()).toBe(false)
    expect(w.find('select').exists()).toBe(false)

    await w.get('[data-testid="confirm-topic"]').trigger('click')
    await flushPromises()
    expect(updateMeta).toHaveBeenCalledWith(
      'p1',
      expect.objectContaining({
        requirements: expect.objectContaining({
          author: expect.objectContaining({ name: '科技记者' }),
        }),
      }),
    )
    expect(w.emitted('go')).toEqual([['research']])
  })

  it('keeps the default role when planning a direction', async () => {
    vi.mocked(client.apiSend).mockResolvedValue({ brief: { theme: '新方向' } })
    const pinia = createPinia()
    setActivePinia(pinia)
    const project = makeProject()
    useProjectsStore().current = project
    const w = mount(StepTopic, { props: { project }, global: { plugins: [pinia] } })

    await w.findAll('.acts button')[0]!.trigger('click')
    await flushPromises()
    expect(client.apiSend).toHaveBeenCalledWith(
      '/projects/p1/brief/preview',
      'POST',
      { topic: '选题', notes: '' },
    )
  })
})

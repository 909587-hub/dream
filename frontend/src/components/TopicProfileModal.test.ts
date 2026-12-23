// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import * as topicsApi from '../api/topics'
import type { TopicProfile } from '../api/topics'
import { useUiStore } from '../stores/ui'
import TopicProfileModal from './TopicProfileModal.vue'

vi.mock('../api/topics', () => ({
  saveTopicProfile: vi.fn(),
  getTopicProfile: vi.fn(),
  suggestTopics: vi.fn(),
}))

function makeProfile(overrides: Partial<TopicProfile> = {}): TopicProfile {
  return {
    directions: ['AI', '职场'],
    target_reader: '职场人',
    content_style: '干货',
    blacklist: ['八卦'],
    evergreen_topics: ['AI 教程'],
    default_include_hot: true,
    max_topics: 8,
    ...overrides,
  }
}

function setup(profile = makeProfile()) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const ui = useUiStore()
  const w = mount(TopicProfileModal, {
    props: { open: true, profile },
    global: { plugins: [pinia] },
  })
  return { w, ui }
}

describe('TopicProfileModal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('fills fields from the profile and shows direction tags', () => {
    const { w } = setup()
    expect((w.get('[data-testid="profile-directions"]').element as HTMLTextAreaElement).value).toBe(
      'AI\n职场',
    )
    expect((w.get('[data-testid="profile-reader"]').element as HTMLInputElement).value).toBe(
      '职场人',
    )
    expect((w.get('[data-testid="profile-style"]').element as HTMLSelectElement).value).toBe('干货')
    expect(w.get('[data-testid="profile-tags"]').text()).toContain('AI')
    expect(w.get('[data-testid="profile-tags"]').text()).toContain('职场')
    expect((w.get('[data-testid="profile-include-hot"]').element as HTMLInputElement).checked).toBe(
      true,
    )
    expect(
      (w.get('[data-testid="profile-max-topics"]').element as HTMLInputElement).value,
    ).toBe('8')
  })

  it('saves normalized lists through the API and emits saved + close', async () => {
    const saved = makeProfile({ directions: ['AI', '消费'], max_topics: 12 })
    vi.mocked(topicsApi.saveTopicProfile).mockResolvedValue({ profile: saved })
    const { w, ui } = setup()
    await w.get('[data-testid="profile-directions"]').setValue(' AI，消费 , \n')
    await w.get('[data-testid="profile-reader"]').setValue(' 中小商家 ')
    await w.get('[data-testid="profile-style"]').setValue('故事')
    await w.get('[data-testid="profile-blacklist"]').setValue('八卦\n标题党')
    await w.get('[data-testid="profile-evergreen"]').setValue('AI 教程')
    await w.get('[data-testid="profile-include-hot"]').setValue(false)
    await w.get('[data-testid="profile-max-topics"]').setValue('12')
    await w.get('[data-testid="profile-save"]').trigger('click')
    await flushPromises()

    expect(topicsApi.saveTopicProfile).toHaveBeenCalledWith({
      directions: ['AI', '消费'],
      target_reader: '中小商家',
      content_style: '故事',
      blacklist: ['八卦', '标题党'],
      evergreen_topics: ['AI 教程'],
      default_include_hot: false,
      max_topics: 12,
    })
    expect(w.emitted('saved')?.[0]).toEqual([saved])
    expect(w.emitted('close')).toBeTruthy()
    expect(ui.toast?.message).toBe('选题偏好已保存')
    expect(ui.toast?.isErr).toBe(false)
  })

  it('shows an error toast when saving fails', async () => {
    vi.mocked(topicsApi.saveTopicProfile).mockRejectedValue(new Error('保存失败'))
    const { w, ui } = setup()
    await w.get('[data-testid="profile-save"]').trigger('click')
    await flushPromises()
    expect(ui.toast?.message).toBe('保存失败')
    expect(ui.toast?.isErr).toBe(true)
    expect(w.emitted('close')).toBeUndefined()
  })

  it('does not save on cancel', async () => {
    const { w } = setup()
    await w.get('[data-testid="profile-cancel"]').trigger('click')
    expect(topicsApi.saveTopicProfile).not.toHaveBeenCalled()
    expect(w.emitted('close')).toBeTruthy()
  })

  it('renders nothing when closed', () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const w = mount(TopicProfileModal, {
      props: { open: false, profile: makeProfile() },
      global: { plugins: [pinia] },
    })
    expect(w.find('[data-testid="profile-modal"]').exists()).toBe(false)
  })
})

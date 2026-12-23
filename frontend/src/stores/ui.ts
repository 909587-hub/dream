import { defineStore } from 'pinia'
import { ref } from 'vue'

export interface ToastState {
  message: string
  isErr: boolean
}

export interface TopicMeta {
  keywords?: string[]
  type?: string
  framework?: string
  score?: number
}

export interface TopicPrefill {
  topic?: string
  notes?: string
  topicMeta?: TopicMeta
}

export const useUiStore = defineStore('ui', () => {
  const toast = ref<ToastState | null>(null)
  const lightboxSrc = ref<string | null>(null)
  const newTopicOpen = ref(false)
  /** 从选题推荐带入新建弹窗的预填内容；普通「新建选题」时为 null */
  const newTopicPrefill = ref<TopicPrefill | null>(null)
  let timer: ReturnType<typeof setTimeout> | undefined

  function notify(message: string, isErr = false): void {
    toast.value = { message, isErr }
    if (timer) clearTimeout(timer)
    timer = setTimeout(() => {
      toast.value = null
    }, isErr ? 6000 : 3000)
  }

  function openLightbox(src: string): void {
    lightboxSrc.value = src
  }

  function closeLightbox(): void {
    lightboxSrc.value = null
  }

  function openNewTopic(prefill?: TopicPrefill): void {
    newTopicPrefill.value = prefill ?? null
    newTopicOpen.value = true
  }

  function closeNewTopic(): void {
    newTopicOpen.value = false
    newTopicPrefill.value = null
  }

  /** Esc：优先关弹层，其次关图片预览 */
  function escape(): void {
    if (newTopicOpen.value) {
      closeNewTopic()
      return
    }
    lightboxSrc.value = null
  }

  return {
    toast,
    lightboxSrc,
    newTopicOpen,
    newTopicPrefill,
    notify,
    openLightbox,
    closeLightbox,
    openNewTopic,
    closeNewTopic,
    escape,
  }
})

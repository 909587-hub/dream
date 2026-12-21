import { defineStore } from 'pinia'
import { ref } from 'vue'

export interface ToastState {
  message: string
  isErr: boolean
}

export const useUiStore = defineStore('ui', () => {
  const toast = ref<ToastState | null>(null)
  const lightboxSrc = ref<string | null>(null)
  const newTopicOpen = ref(false)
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

  function openNewTopic(): void {
    newTopicOpen.value = true
  }

  function closeNewTopic(): void {
    newTopicOpen.value = false
  }

  /** Esc：优先关弹层，其次关图片预览 */
  function escape(): void {
    if (newTopicOpen.value) {
      newTopicOpen.value = false
      return
    }
    lightboxSrc.value = null
  }

  return {
    toast,
    lightboxSrc,
    newTopicOpen,
    notify,
    openLightbox,
    closeLightbox,
    openNewTopic,
    closeNewTopic,
    escape,
  }
})

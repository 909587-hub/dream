import { defineStore } from 'pinia'
import { ref } from 'vue'

/**
 * 各步骤当前表单里的“即将提交参数”。
 * 步骤组件把本地草稿（还没点提交）写进来，SkillPanel 据此显示与真实提交一致的预览。
 */
export const useSkillStore = defineStore('skill', () => {
  const drafts = ref<Record<string, Record<string, unknown>>>({})

  function draftKey(projectId: string, skill: string): string {
    return `${projectId}:${skill}`
  }

  function setDraft(projectId: string, skill: string, params: Record<string, unknown>): void {
    drafts.value = { ...drafts.value, [draftKey(projectId, skill)]: params }
  }

  function draftFor(projectId: string, skill: string): Record<string, unknown> {
    return drafts.value[draftKey(projectId, skill)] ?? {}
  }

  return { drafts, setDraft, draftFor }
})

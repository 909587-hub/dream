import { defineStore } from 'pinia'
import { ref } from 'vue'
import * as api from '../api/projects'
import type { CreateProjectPayload, ProjectPatch } from '../api/projects'
import type { Outline, Project, ProjectSummary } from '../types/project'

export const useProjectsStore = defineStore('projects', () => {
  const list = ref<ProjectSummary[]>([])
  const current = ref<Project | null>(null)
  const loading = ref(false)

  async function loadList(): Promise<void> {
    try {
      list.value = (await api.getProjects()).projects
    } catch {
      list.value = []
    }
  }

  async function load(id: string): Promise<Project> {
    loading.value = true
    try {
      const { project } = await api.getProject(id)
      current.value = project
      return project
    } finally {
      loading.value = false
    }
  }

  /** 刷新当前项目与列表（任务完成后、换封面后调用） */
  async function refresh(): Promise<void> {
    const id = current.value?.id
    if (id) await load(id)
    await loadList()
  }

  async function create(payload: CreateProjectPayload): Promise<Project> {
    const { project } = await api.createProject(payload)
    current.value = project
    await loadList()
    return project
  }

  async function remove(id: string): Promise<void> {
    await api.deleteProject(id)
    if (current.value?.id === id) current.value = null
    await loadList()
  }

  async function updateMeta(id: string, patch: ProjectPatch): Promise<Project> {
    const { project } = await api.updateProject(id, patch)
    if (current.value?.id === id) current.value = project
    await loadList()
    return project
  }

  async function saveArticle(sections: { id: string; markdown: string }[], intro?: string): Promise<Project> {
    if (!current.value) throw new Error('没有打开的项目')
    const { project } = await api.saveArticle(current.value.id, sections, intro)
    current.value = project
    await loadList()
    return project
  }

  async function saveBrief(brief: Record<string, string>): Promise<void> {
    if (!current.value) throw new Error('没有打开的项目')
    const { project } = await api.saveBrief(current.value.id, brief)
    if (current.value?.id === project.id) current.value = project
  }

  async function saveOutline(outline: Outline): Promise<Project> {
    if (!current.value) throw new Error('没有打开的项目')
    const { project } = await api.saveOutline(current.value.id, outline)
    current.value = project
    await loadList()
    return project
  }

  async function layout(options: Record<string, unknown>): Promise<Project> {
    if (!current.value) throw new Error('没有打开的项目')
    const { project } = await api.runLayout(current.value.id, options)
    current.value = project
    await loadList()
    return project
  }

  async function uploadImage(sectionId: string, file: File): Promise<void> {
    if (!current.value) throw new Error('没有打开的项目')
    const { project } = await api.uploadIllustration(current.value.id, sectionId, file)
    if (current.value?.id === project.id) current.value = project
    await loadList()
  }

  async function chooseImage(sectionId: string, candidateId: string | null, locked?: boolean): Promise<Project> {
    if (!current.value) throw new Error('没有打开的项目')
    const { project } = await api.chooseIllustration(current.value.id, sectionId, candidateId, locked)
    if (current.value?.id === project.id) current.value = project
    return project
  }

  async function pickImage(sectionId: string, imageUrl: string): Promise<Project> {
    if (!current.value) throw new Error('没有打开的项目')
    const { project } = await api.pickIllustrationImage(current.value.id, sectionId, imageUrl)
    if (current.value?.id === project.id) current.value = project
    return project
  }

  async function updateCaption(sectionId: string, candidateId: string, caption: string): Promise<Project> {
    if (!current.value) throw new Error('没有打开的项目')
    const { project } = await api.updateIllustrationCaption(current.value.id, sectionId, candidateId, caption)
    if (current.value?.id === project.id) current.value = project
    return project
  }

  async function chooseCover(variantId: string | null): Promise<Project> {
    if (!current.value) throw new Error('没有打开的项目')
    const { project } = await api.chooseCover(current.value.id, variantId)
    current.value = project
    await loadList()
    return project
  }

  function clear(): void {
    current.value = null
  }

  return {
    list,
    current,
    loading,
    loadList,
    load,
    refresh,
    create,
    remove,
    updateMeta,
    saveArticle,
    saveOutline,
    saveBrief,
    layout,
    chooseImage,
    pickImage,
    updateCaption,
    uploadImage,
    chooseCover,
    clear,
  }
})

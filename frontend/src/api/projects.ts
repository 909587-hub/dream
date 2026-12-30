import { apiGet, apiSend } from './client'
import type {
  Outline,
  Project,
  ProjectSummary,
  Requirements,
} from '../types/project'

export interface CreateProjectPayload {
  topic: string
  notes: string
  requirements: Partial<Requirements>
}

export interface ProjectPatch {
  topic?: string
  notes?: string
  requirements?: Requirements
}

export function getProjects(): Promise<{ projects: ProjectSummary[] }> {
  return apiGet<{ projects: ProjectSummary[] }>('/projects')
}

export function getProject(id: string): Promise<{ project: Project }> {
  return apiGet<{ project: Project }>(`/projects/${encodeURIComponent(id)}`)
}

export function createProject(payload: CreateProjectPayload): Promise<{ project: Project }> {
  return apiSend<{ project: Project }>('/projects', 'POST', payload)
}

export function updateProject(id: string, patch: ProjectPatch): Promise<{ project: Project }> {
  return apiSend<{ project: Project }>(`/projects/${encodeURIComponent(id)}`, 'PUT', patch)
}

export function deleteProject(id: string): Promise<{ ok: boolean }> {
  return apiSend<{ ok: boolean }>(`/projects/${encodeURIComponent(id)}`, 'DELETE')
}

export function saveArticle(
  id: string,
  sections: { id: string; markdown: string }[],
  intro?: string,
): Promise<{ project: Project }> {
  return apiSend<{ project: Project }>(
    `/projects/${encodeURIComponent(id)}/article`,
    'PUT',
    { article: { sections, intro } },
  )
}

export function saveBrief(id: string, brief: Record<string, string>): Promise<{ project: Project }> {
  return apiSend(`/projects/${encodeURIComponent(id)}/brief`, 'PUT', brief)
}

export function saveOutline(id: string, outline: Outline): Promise<{ project: Project }> {
  return apiSend<{ project: Project }>(
    `/projects/${encodeURIComponent(id)}/outline`,
    'PUT',
    { outline },
  )
}

export function runLayout(
  id: string,
  options: Record<string, unknown>,
): Promise<{ project: Project }> {
  return apiSend<{ project: Project }>(
    `/projects/${encodeURIComponent(id)}/layout`,
    'POST',
    { options },
  )
}

export function uploadIllustration(id: string, sectionId: string, file: File) {
  return apiSend<{ project: Project }>(
    `/projects/${encodeURIComponent(id)}/illustrate/${encodeURIComponent(sectionId)}/upload`,
    'POST', file,
  )
}

export function chooseIllustration(
  id: string,
  sectionId: string,
  candidateId: string | null,
  locked?: boolean,
): Promise<{ project: Project }> {
  return apiSend<{ project: Project }>(
    `/projects/${encodeURIComponent(id)}/illustrate/${encodeURIComponent(sectionId)}/choose`,
    'PUT',
    { candidateId, locked },
  )
}

export function pickIllustrationImage(
  id: string,
  sectionId: string,
  imageUrl: string,
): Promise<{ project: Project }> {
  return apiSend<{ project: Project }>(
    `/projects/${encodeURIComponent(id)}/illustrate/${encodeURIComponent(sectionId)}/gallery`,
    'PUT',
    { imageUrl },
  )
}

export function updateIllustrationCaption(
  id: string,
  sectionId: string,
  candidateId: string,
  caption: string,
): Promise<{ project: Project }> {
  return apiSend<{ project: Project }>(
    `/projects/${encodeURIComponent(id)}/illustrate/${encodeURIComponent(sectionId)}/caption`,
    'PUT',
    { candidateId, caption },
  )
}

export function chooseCover(id: string, variantId: string | null): Promise<{ project: Project }> {
  return apiSend<{ project: Project }>(
    `/projects/${encodeURIComponent(id)}/cover/choose`,
    'PUT',
    { variantId },
  )
}

export function previewUrl(id: string): string {
  return `/api/projects/${encodeURIComponent(id)}/preview`
}

export function exportMarkdownUrl(id: string): string {
  return `/api/projects/${encodeURIComponent(id)}/export.md`
}

export function exportHtmlUrl(id: string): string {
  return `/api/projects/${encodeURIComponent(id)}/export.html`
}

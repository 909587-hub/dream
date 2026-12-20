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

export function chooseIllustration(
  id: string,
  sectionId: string,
  candidateId: string | null,
): Promise<{ project: Project }> {
  return apiSend<{ project: Project }>(
    `/projects/${encodeURIComponent(id)}/illustrate/${encodeURIComponent(sectionId)}/choose`,
    'PUT',
    { candidateId },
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

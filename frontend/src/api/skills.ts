import { apiGet, apiSend } from './client'
import type { SkillManifest, SkillPreview, SkillRun } from '../types/project'

export function getSkills(): Promise<{ skills: SkillManifest[] }> {
  return apiGet<{ skills: SkillManifest[] }>('/skills')
}

export function previewSkill(
  projectId: string,
  skill: string,
  params: Record<string, unknown> = {},
): Promise<SkillPreview> {
  return apiSend<SkillPreview>(
    `/projects/${encodeURIComponent(projectId)}/skills/${encodeURIComponent(skill)}/preview`,
    'POST',
    { params },
  )
}

export function listSkillRuns(
  projectId: string,
  skill: string,
  limit = 5,
): Promise<{ runs: SkillRun[] }> {
  const query = new URLSearchParams({ skill, limit: String(limit) })
  return apiGet<{ runs: SkillRun[] }>(
    `/projects/${encodeURIComponent(projectId)}/skill-runs?${query.toString()}`,
  )
}

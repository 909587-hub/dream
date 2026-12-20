import { apiGet, apiSend } from './client'
import type { JobInfo, StepJobResponse, StepKey } from '../types/project'

export function startStep(
  projectId: string,
  step: StepKey,
  params: Record<string, unknown> = {},
): Promise<StepJobResponse> {
  return apiSend<StepJobResponse>(
    `/projects/${encodeURIComponent(projectId)}/steps/${step}`,
    'POST',
    params,
  )
}

export function getJob(jobId: string): Promise<{ job: JobInfo }> {
  return apiGet<{ job: JobInfo }>(`/jobs/${encodeURIComponent(jobId)}`)
}

export function cancelJob(jobId: string): Promise<{ job: JobInfo }> {
  return apiSend<{ job: JobInfo }>(`/jobs/${encodeURIComponent(jobId)}/cancel`, 'POST')
}

export function retryJob(jobId: string): Promise<StepJobResponse> {
  return apiSend<StepJobResponse>(`/jobs/${encodeURIComponent(jobId)}/retry`, 'POST')
}

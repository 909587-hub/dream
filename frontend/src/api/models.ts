import { apiGet, apiSend } from './client'
import type {
  ModelProviderPatch,
  ModelRolePatch,
  ModelsView,
  ModelUpdateResponse,
  ProviderTestResult,
} from '../types/models'

export function getModels(): Promise<ModelsView> {
  return apiGet<ModelsView>('/models')
}

export function updateModelRole(name: string, patch: ModelRolePatch): Promise<ModelUpdateResponse> {
  return apiSend<ModelUpdateResponse>(`/models/roles/${encodeURIComponent(name)}`, 'PUT', patch)
}

export function saveModelProvider(
  name: string,
  patch: ModelProviderPatch,
): Promise<ModelUpdateResponse> {
  return apiSend<ModelUpdateResponse>(
    `/models/providers/${encodeURIComponent(name)}`,
    'PUT',
    patch,
  )
}

export function deleteModelProvider(name: string): Promise<ModelUpdateResponse> {
  return apiSend<ModelUpdateResponse>(
    `/models/providers/${encodeURIComponent(name)}`,
    'DELETE',
  )
}

export function testModelProvider(name: string): Promise<ProviderTestResult> {
  return apiSend<ProviderTestResult>(
    `/models/providers/${encodeURIComponent(name)}/test`,
    'POST',
  )
}

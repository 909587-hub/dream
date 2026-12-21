export interface ModelRoleView {
  name: string
  label: string
  provider: string
  model: string
  api: string
  temperature: number | null
  maxOutputTokens: number | null
  ready: boolean
  reason: string
}

export interface ModelProviderView {
  name: string
  label: string
  kind: string
  baseUrl: string
  apiKeyEnv: string
  apiKeySet: boolean
  apiKeySource: string
}

export interface ModelsView {
  roles: ModelRoleView[]
  providers: Record<string, ModelProviderView>
  kinds: string[]
  apis: string[]
}

export interface ModelRolePatch {
  provider?: string
  model?: string
  api?: string
  temperature?: number | string
}

export interface ModelProviderPatch {
  label?: string
  kind?: string
  baseUrl?: string
  apiKey?: string
}

export interface ModelUpdateResponse {
  models: ModelsView
  roles: import('./health').RoleStatus[]
}

export interface ProviderTestResult {
  ok: boolean
  status?: number
  count?: number
  models?: string[]
  error?: string
}

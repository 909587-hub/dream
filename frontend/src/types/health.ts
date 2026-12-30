export interface RoleStatus {
  role: string
  label: string
  provider: string
  model: string
  ready: boolean
  reason: string
}

export interface SearchStatus {
  provider: string
  label: string
  ready: boolean
  probed: boolean
  reason?: string
  degraded: boolean
}

export interface CatalogItem {
  key: string
  label: string
}

export interface ImagePolicy {
  preferOriginal: boolean
  fallbackToGenerated: boolean
  candidatesPerSection: number
  minWidth: number
  trustedDomainHint: string[]
}

export interface HealthResponse {
  roles: RoleStatus[]
  search: SearchStatus[]
  themes: CatalogItem[]
  coverStyles: CatalogItem[]
  coverFonts: CatalogItem[]
  coverTextThemes?: CatalogItem[]
  articleTypes?: CatalogItem[]
  imagePolicy: ImagePolicy
}

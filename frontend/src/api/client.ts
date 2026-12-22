export class ApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(message: string, status: number, code = '') {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

async function toError(res: Response): Promise<ApiError> {
  let message = `请求失败（HTTP ${res.status}）`
  let code = ''
  try {
    const data = (await res.json()) as {
      error?: { code?: string; message?: string }
      detail?: unknown
    }
    if (data.error?.message) {
      message = data.error.message
      code = data.error.code || ''
    } else if (typeof data.detail === 'string') {
      message = data.detail
    }
  } catch {
    // 响应体不是 JSON，保留默认文案
  }
  return new ApiError(message, res.status, code)
}

export async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(`/api${path}`, { headers: { Accept: 'application/json' } })
  if (!res.ok) throw await toError(res)
  return (await res.json()) as T
}

export async function apiSend<T>(
  path: string,
  method: 'POST' | 'PUT' | 'DELETE',
  body?: unknown,
): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  const init: RequestInit = { method, headers }
  if (body instanceof Blob) {
    init.body = body
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(body)
  }
  const res = await fetch(`/api${path}`, init)
  if (!res.ok) throw await toError(res)
  return (await res.json()) as T
}

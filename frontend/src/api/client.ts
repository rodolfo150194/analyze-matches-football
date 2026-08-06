import { getSessionToken } from './auth/client'

const API_BASE = import.meta.env.VITE_API_URL || '/api'

export class ApiError extends Error {
  status: number
  /** Parsed JSON body of the error response, when it carried one. */
  body: unknown

  constructor(status: number, message: string, body?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.body = body
  }
}

type QueryParams = Record<string, string | number | boolean | undefined>

function buildUrl(path: string, params?: QueryParams): string {
  const url = `${API_BASE}${path}`
  if (!params) return url

  const searchParams = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) {
      searchParams.append(key, String(value))
    }
  }

  const queryString = searchParams.toString()
  return queryString ? `${url}?${queryString}` : url
}

async function readResponseJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let body: unknown
    try {
      body = await response.json()
    } catch {
      body = undefined
    }
    throw new ApiError(response.status, `API request failed: ${response.status} ${response.statusText}`, body)
  }
  return response.json() as Promise<T>
}

/** Session token header, when a session exists (allauth X-Session-Token). */
function sessionHeaders(): Record<string, string> | undefined {
  const token = getSessionToken()
  return token ? { 'X-Session-Token': token } : undefined
}

export async function apiClient<T>(path: string, params?: QueryParams): Promise<T> {
  const url = buildUrl(path, params)
  const headers = sessionHeaders()
  const response = headers ? await fetch(url, { headers }) : await fetch(url)
  return readResponseJson<T>(response)
}

/** POST with an optional JSON body (e.g. starting a calibration job). */
export async function apiPost<T>(path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const session = sessionHeaders()
  if (session) headers['X-Session-Token'] = session['X-Session-Token']

  const response = await fetch(buildUrl(path), {
    method: 'POST',
    headers: Object.keys(headers).length ? headers : undefined,
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  return readResponseJson<T>(response)
}

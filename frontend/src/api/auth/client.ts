import type { AuthEnvelope } from './types'

const API_BASE = import.meta.env.VITE_API_URL || '/api'
// allauth headless "app" client — token-based, not cookies, so it works
// across the frontend/backend domain split in production.
const AUTH_BASE = `${API_BASE}/auth/app/v1/auth`

const SESSION_TOKEN_KEY = 'onside-session-token'

export function getSessionToken(): string | null {
  return localStorage.getItem(SESSION_TOKEN_KEY)
}

function setSessionToken(token: string | null): void {
  if (token) {
    localStorage.setItem(SESSION_TOKEN_KEY, token)
  } else {
    localStorage.removeItem(SESSION_TOKEN_KEY)
  }
}

/**
 * Always resolves with the parsed envelope, even on 400/401 — allauth uses
 * those statuses for expected states (wrong password, pending email
 * verification), not just hard errors, so callers inspect `.status` /
 * `.data.flows` themselves instead of a thrown exception.
 */
async function authRequest(method: 'GET' | 'POST' | 'DELETE', path: string, body?: unknown): Promise<AuthEnvelope> {
  const token = getSessionToken()
  const response = await fetch(`${AUTH_BASE}${path}`, {
    method,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { 'X-Session-Token': token } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const envelope = (await response.json()) as AuthEnvelope

  if (envelope.meta?.session_token) {
    setSessionToken(envelope.meta.session_token)
  } else if (path === '/session' && method === 'DELETE') {
    setSessionToken(null)
  }
  return envelope
}

export const authApi = {
  session: () => authRequest('GET', '/session'),
  logout: () => authRequest('DELETE', '/session'),
  signup: (email: string, password: string) => authRequest('POST', '/signup', { email, password }),
  login: (email: string, password: string) => authRequest('POST', '/login', { email, password }),
  verifyEmail: (key: string) => authRequest('POST', '/email/verify', { key }),
  resendVerificationEmail: () => authRequest('POST', '/email/verify/resend'),
  googleLogin: (idToken: string, clientId: string) =>
    authRequest('POST', '/provider/token', {
      provider: 'google',
      process: 'login',
      token: { client_id: clientId, id_token: idToken },
    }),
}

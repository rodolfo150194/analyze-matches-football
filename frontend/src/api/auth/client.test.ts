import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { authApi, getSessionToken } from './client'

function jsonResponse(body: unknown) {
  return { json: vi.fn().mockResolvedValue(body) } as unknown as Response
}

describe('authApi', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn())
    localStorage.clear()
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('stores the session token from a successful login response', async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ status: 200, data: { user: {} }, meta: { is_authenticated: true, session_token: 'tok-123' } }),
    )

    await authApi.login('a@b.com', 'pw')

    expect(getSessionToken()).toBe('tok-123')
  })

  it('attaches the stored session token as X-Session-Token on later requests', async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ status: 200, data: {}, meta: { is_authenticated: true, session_token: 'tok-456' } }),
    )
    await authApi.login('a@b.com', 'pw')

    vi.mocked(fetch).mockResolvedValue(jsonResponse({ status: 200, data: {}, meta: { is_authenticated: true } }))
    await authApi.session()

    const [, options] = vi.mocked(fetch).mock.calls[1]
    const headers = options?.headers as Record<string, string> | undefined
    expect(headers?.['X-Session-Token']).toBe('tok-456')
  })

  it('clears the stored token on logout', async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ status: 200, data: {}, meta: { is_authenticated: true, session_token: 'tok-789' } }),
    )
    await authApi.login('a@b.com', 'pw')
    expect(getSessionToken()).toBe('tok-789')

    vi.mocked(fetch).mockResolvedValue(jsonResponse({ status: 401, data: {}, meta: { is_authenticated: false } }))
    await authApi.logout()

    expect(getSessionToken()).toBeNull()
  })

  it('does not throw on a 400 validation-error response (no meta)', async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ status: 400, errors: [{ message: 'Invalid or expired key.', code: 'invalid_or_expired_key' }] }),
    )

    const envelope = await authApi.verifyEmail('bad-key')

    expect(envelope.status).toBe(400)
    expect(envelope.meta).toBeUndefined()
  })
})

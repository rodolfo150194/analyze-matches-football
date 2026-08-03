import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { sessionQueryKey, useLoginMutation, useVerifyEmailQuery } from './queries'

function jsonResponse(body: unknown) {
  return { json: vi.fn().mockResolvedValue(body) } as unknown as Response
}

function wrapperFor(queryClient: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  }
}

describe('auth mutations and the shared session cache', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn())
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('caches a genuine auth response (login) under the session query key', async () => {
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ status: 200, data: { user: { email: 'a@b.com' } }, meta: { is_authenticated: true } }),
    )
    const queryClient = new QueryClient()

    const { result } = renderHook(() => useLoginMutation(), { wrapper: wrapperFor(queryClient) })
    result.current.mutate({ email: 'a@b.com', password: 'pw' })
    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    expect(queryClient.getQueryData(sessionQueryKey)).toMatchObject({ meta: { is_authenticated: true } })
  })

  it('does not overwrite the session cache with a bare validation error (no meta)', async () => {
    const queryClient = new QueryClient()
    queryClient.setQueryData(sessionQueryKey, {
      status: 200,
      data: { user: { email: 'still-logged-in@b.com' } },
      meta: { is_authenticated: true },
    })
    vi.mocked(fetch).mockResolvedValue(
      jsonResponse({ status: 400, errors: [{ message: 'Invalid or expired key.', code: 'invalid_or_expired_key' }] }),
    )

    const { result } = renderHook(() => useVerifyEmailQuery('bad-key'), { wrapper: wrapperFor(queryClient) })
    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    // Regression: this used to clobber the cache with a `meta`-less envelope,
    // which crashed AppHeader's `sessionQuery.data.meta.is_authenticated` read.
    expect(queryClient.getQueryData(sessionQueryKey)).toMatchObject({
      data: { user: { email: 'still-logged-in@b.com' } },
    })
  })
})

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, apiClient } from './client'

describe('apiClient', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn())
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('builds the request URL with query params for a filtered call', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: true,
      status: 200,
      statusText: 'OK',
      json: vi.fn().mockResolvedValue({ results: [] }),
    } as unknown as Response)

    await apiClient('/matches/', { competition: 5, season: 2026 })

    expect(fetch).toHaveBeenCalledWith('/api/matches/?competition=5&season=2026')
  })

  it('omits undefined params from the query string', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: true,
      status: 200,
      statusText: 'OK',
      json: vi.fn().mockResolvedValue({}),
    } as unknown as Response)

    await apiClient('/matches/', { competition: 5, status: undefined })

    expect(fetch).toHaveBeenCalledWith('/api/matches/?competition=5')
  })

  it('requests without a query string when no params are given', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: true,
      status: 200,
      statusText: 'OK',
      json: vi.fn().mockResolvedValue({}),
    } as unknown as Response)

    await apiClient('/leagues/')

    expect(fetch).toHaveBeenCalledWith('/api/leagues/')
  })

  it('throws an ApiError with the response status on a non-2xx response', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: false,
      status: 404,
      statusText: 'Not Found',
      json: vi.fn(),
    } as unknown as Response)

    await expect(apiClient('/matches/999/')).rejects.toBeInstanceOf(ApiError)
    await expect(apiClient('/matches/999/')).rejects.toMatchObject({ status: 404 })
  })
})

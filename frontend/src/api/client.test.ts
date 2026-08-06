import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, apiClient, apiPost } from './client'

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

describe('apiPost', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn())
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('POSTs with a JSON body and content-type header', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: true,
      status: 201,
      statusText: 'Created',
      json: vi.fn().mockResolvedValue({ id: 7, status: 'pending' }),
    } as unknown as Response)

    await apiPost('/sync/start/', { seasons: '2026' })

    expect(fetch).toHaveBeenCalledWith('/api/sync/start/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ seasons: '2026' }),
    })
  })

  it('POSTs without a body and without content-type', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: true,
      status: 201,
      statusText: 'Created',
      json: vi.fn().mockResolvedValue({ id: 8 }),
    } as unknown as Response)

    await apiPost('/sync/start/')

    expect(fetch).toHaveBeenCalledWith('/api/sync/start/', {
      method: 'POST',
      headers: undefined,
      body: undefined,
    })
  })

  it('throws an ApiError on a non-2xx response', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: false,
      status: 500,
      statusText: 'Server Error',
      json: vi.fn(),
    } as unknown as Response)

    await expect(apiPost('/sync/start/')).rejects.toBeInstanceOf(ApiError)
    await expect(apiPost('/sync/start/')).rejects.toMatchObject({ status: 500 })
  })
})

describe('session token header', () => {
  const TOKEN_KEY = 'onside-session-token'

  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn())
    window.localStorage.setItem(TOKEN_KEY, 'tok-123')
  })

  afterEach(() => {
    window.localStorage.removeItem(TOKEN_KEY)
    vi.unstubAllGlobals()
  })

  it('attaches X-Session-Token to apiClient GET requests', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: true,
      status: 200,
      statusText: 'OK',
      json: vi.fn().mockResolvedValue({ job: null }),
    } as unknown as Response)

    await apiClient('/trend-calibration/12/')

    expect(fetch).toHaveBeenCalledWith('/api/trend-calibration/12/', {
      headers: { 'X-Session-Token': 'tok-123' },
    })
  })

  it('attaches X-Session-Token to apiPost alongside content-type', async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: true,
      status: 201,
      statusText: 'Created',
      json: vi.fn().mockResolvedValue({ id: 1 }),
    } as unknown as Response)

    await apiPost('/trend-calibration/start/', { start_date: '2024-01-01' })

    expect(fetch).toHaveBeenCalledWith('/api/trend-calibration/start/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Session-Token': 'tok-123' },
      body: JSON.stringify({ start_date: '2024-01-01' }),
    })
  })

  it('does not attach the header when no session token is stored', async () => {
    window.localStorage.removeItem(TOKEN_KEY)
    vi.mocked(fetch).mockResolvedValue({
      ok: true,
      status: 200,
      statusText: 'OK',
      json: vi.fn().mockResolvedValue({}),
    } as unknown as Response)

    await apiClient('/matches/')

    expect(fetch).toHaveBeenCalledWith('/api/matches/')
  })
})

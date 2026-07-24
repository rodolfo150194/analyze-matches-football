import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { apiClient } from '../api/client'
import { SearchBox } from './SearchBox'
import type { Paginated, TeamSearchResult } from '../api/types'

vi.mock('../api/client', () => ({
  apiClient: vi.fn(),
}))

const mockedApiClient = vi.mocked(apiClient)

function makeTeam(id: number, name: string): TeamSearchResult {
  return { id, name, short_name: name.slice(0, 3).toUpperCase(), tla: name.slice(0, 3).toUpperCase(), crest_url: null, competition_id: 1 }
}

function EquipoEcho() {
  const params = useParams()
  return <div>teamId={params.teamId}</div>
}

function renderSearchBox() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/']}>
        <SearchBox />
        <Routes>
          <Route path="/equipo/:teamId" element={<EquipoEcho />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('SearchBox', () => {
  it('does not query or show a dropdown while the term is under 2 characters', async () => {
    const user = userEvent.setup()
    renderSearchBox()

    await user.type(screen.getByRole('combobox'), 'a')

    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
    expect(mockedApiClient).not.toHaveBeenCalled()
  })

  it('shows matching teams once the debounced search resolves', async () => {
    const response: Paginated<TeamSearchResult> = {
      count: 1,
      next: null,
      previous: null,
      results: [makeTeam(7, 'Real Madrid')],
    }
    mockedApiClient.mockResolvedValue(response)
    const user = userEvent.setup()
    renderSearchBox()

    await user.type(screen.getByRole('combobox'), 'real')

    expect(await screen.findByRole('option', { name: 'Real Madrid' })).toBeInTheDocument()
    expect(mockedApiClient).toHaveBeenCalledWith('/teams/', { search: 'real' })
  })

  it('shows an empty-results message when the search returns nothing', async () => {
    mockedApiClient.mockResolvedValue({ count: 0, next: null, previous: null, results: [] })
    const user = userEvent.setup()
    renderSearchBox()

    await user.type(screen.getByRole('combobox'), 'zzzz')

    expect(await screen.findByText(/sin resultados/i)).toBeInTheDocument()
  })

  it('shows an error message when the search fails', async () => {
    mockedApiClient.mockRejectedValue(new Error('network error'))
    const user = userEvent.setup()
    renderSearchBox()

    await user.type(screen.getByRole('combobox'), 'real')

    expect(await screen.findByText(/no se pudo buscar equipos/i)).toBeInTheDocument()
  })

  it('navigates to the team page and closes the dropdown when a result is selected', async () => {
    const response: Paginated<TeamSearchResult> = {
      count: 1,
      next: null,
      previous: null,
      results: [makeTeam(7, 'Real Madrid')],
    }
    mockedApiClient.mockResolvedValue(response)
    const user = userEvent.setup()
    renderSearchBox()

    await user.type(screen.getByRole('combobox'), 'real')
    await user.click(await screen.findByRole('option', { name: 'Real Madrid' }))

    expect(await screen.findByText('teamId=7')).toBeInTheDocument()
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
    expect(screen.getByRole('combobox')).toHaveValue('')
  })

  it('closes the dropdown when Escape is pressed', async () => {
    const response: Paginated<TeamSearchResult> = {
      count: 1,
      next: null,
      previous: null,
      results: [makeTeam(7, 'Real Madrid')],
    }
    mockedApiClient.mockResolvedValue(response)
    const user = userEvent.setup()
    renderSearchBox()

    const input = screen.getByRole('combobox')
    await user.type(input, 'real')
    await screen.findByRole('listbox')

    await user.keyboard('{Escape}')

    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  })
})

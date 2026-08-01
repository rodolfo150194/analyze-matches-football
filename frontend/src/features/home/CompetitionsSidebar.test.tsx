import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { CompetitionsSidebar } from './CompetitionsSidebar'
import type { CompetitionCountryGroup } from './selectors'

const england: CompetitionCountryGroup = {
  country: 'England',
  countryFlag: null,
  competitions: [{ id: 1, name: 'Premier League', code: 'PL', country: 'England', country_code: 'GB', country_flag: null, logo_url: null, current_season: 2025 }],
}

const spain: CompetitionCountryGroup = {
  country: 'Spain',
  countryFlag: null,
  competitions: [{ id: 2, name: 'LaLiga', code: 'PD', country: 'Spain', country_code: 'ES', country_flag: null, logo_url: null, current_season: 2025 }],
}

function renderSidebar(countryGroups: CompetitionCountryGroup[], matchCounts: Map<number, number>) {
  return render(
    <MemoryRouter>
      <CompetitionsSidebar countryGroups={countryGroups} matchCounts={matchCounts} topOffset={0} />
    </MemoryRouter>,
  )
}

describe('CompetitionsSidebar', () => {
  it('links each league to its /tabla/:id page', () => {
    // Both countries have matches today, so both league lists are expanded.
    renderSidebar([england, spain], new Map([[1, 3], [2, 1]]))

    expect(screen.getByRole('link', { name: /Premier League/ })).toHaveAttribute('href', '/tabla/1')
    expect(screen.getByRole('link', { name: /LaLiga/ })).toHaveAttribute('href', '/tabla/2')
  })

  it('shows league lists of countries that have matches', () => {
    renderSidebar([england, spain], new Map([[1, 3]]))

    expect(screen.getByRole('link', { name: /Premier League/ })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /LaLiga/ })).not.toBeInTheDocument()
  })

  it('collapses countries with no matches by default', () => {
    renderSidebar([england, spain], new Map([[2, 1]]))

    expect(screen.getByRole('link', { name: /LaLiga/ })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Premier League/ })).not.toBeInTheDocument()
  })

  it('lets the user expand a collapsed country', async () => {
    const user = userEvent.setup()
    renderSidebar([england, spain], new Map([[2, 1]]))

    await user.click(screen.getByRole('button', { name: /England/ }))

    expect(screen.getByRole('link', { name: /Premier League/ })).toBeInTheDocument()
  })

  it('re-collapses zero-match countries when the day changes', async () => {
    const user = userEvent.setup()
    const { rerender } = renderSidebar([england, spain], new Map([[1, 1], [2, 0]]))

    // England has matches today, so it's expanded — expand Spain too.
    expect(screen.getByRole('link', { name: /Premier League/ })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Spain/ }))
    expect(screen.getByRole('link', { name: /LaLiga/ })).toBeInTheDocument()

    // Next day neither country has matches: both collapse, even Spain
    // which the user had manually expanded.
    rerender(
      <MemoryRouter>
        <CompetitionsSidebar countryGroups={[england, spain]} matchCounts={new Map([[1, 0], [2, 0]])} topOffset={0} />
      </MemoryRouter>,
    )

    expect(screen.queryByRole('link', { name: /Premier League/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /LaLiga/ })).not.toBeInTheDocument()
  })
})

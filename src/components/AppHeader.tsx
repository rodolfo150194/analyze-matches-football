import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useSelectedLeague } from '../app/selected-league-context'
import { useLeaguesQuery } from '../api/leagues'
import { SearchBox } from './SearchBox'

export function AppHeader() {
  const [menuOpen, setMenuOpen] = useState(false)
  const navigate = useNavigate()
  const { selectedLeagueId, setSelectedLeagueId } = useSelectedLeague()
  const leaguesQuery = useLeaguesQuery()

  const leagues = leaguesQuery.data?.results ?? []
  // No league selected yet: default to the first league from the API
  // rather than showing an empty/perpetually-unset dropdown.
  const effectiveLeagueId = selectedLeagueId ?? leagues[0]?.id ?? null
  const effectiveLeagueName =
    leagues.find((league) => league.id === effectiveLeagueId)?.name ?? 'Competiciones'

  return (
    <header className="sticky top-0 z-50 flex flex-wrap items-center justify-between gap-6 border-b border-border-subtle bg-bg/90 px-10 py-4 backdrop-blur">
      <div className="flex flex-wrap items-center gap-6">
        <Link to="/" className="text-text-primary">
          <h1 className="font-display text-xl font-bold">
            OnsideStats<span className="text-accent">.</span>
          </h1>
        </Link>

        <div className="relative">
          <button
            type="button"
            onClick={() => setMenuOpen((open) => !open)}
            className="flex items-center gap-2 rounded-pill border border-border-strong bg-panel px-3.5 py-2 text-sm font-semibold text-text-primary"
          >
            <span>{effectiveLeagueName}</span>
            <span className="text-xs text-text-muted">&#9662;</span>
          </button>

          {menuOpen && (
            <div className="absolute left-0 top-full z-10 mt-2 flex w-max flex-col gap-1 rounded-card border border-border-strong bg-panel p-2.5 shadow-xl">
              {leagues.map((league) => (
                <button
                  key={league.id}
                  type="button"
                  onClick={() => {
                    setSelectedLeagueId(league.id)
                    setMenuOpen(false)
                  }}
                  className="whitespace-nowrap rounded px-3 py-2 text-left text-sm text-text-primary hover:bg-row-hover"
                >
                  {league.name}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        <SearchBox />
        <button
          type="button"
          onClick={() => navigate('/calendario')}
          className="whitespace-nowrap rounded-pill border border-border-strong bg-transparent px-[18px] py-2.5 text-xs font-bold uppercase tracking-[0.03em] text-text-primary"
        >
          Calendario
        </button>
        <button
          type="button"
          onClick={() => effectiveLeagueId !== null && navigate(`/tabla/${effectiveLeagueId}`)}
          disabled={effectiveLeagueId === null}
          className="whitespace-nowrap rounded-pill bg-accent px-[18px] py-2.5 text-xs font-bold uppercase tracking-[0.03em] text-bg disabled:opacity-50"
        >
          Ver tabla
        </button>
      </div>
    </header>
  )
}

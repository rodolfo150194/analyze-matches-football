import { Link, useNavigate } from 'react-router-dom'
import { useLeaguesQuery } from '../api/leagues'
import { SearchBox } from './SearchBox'
import { SportSelector } from './SportSelector'

export function AppHeader() {
  const navigate = useNavigate()
  const leaguesQuery = useLeaguesQuery()

  const leagues = leaguesQuery.data?.results ?? []
  // "Ver tabla" has no per-league context to jump to anymore (that lived in
  // the removed league Context) — default to the first league, same
  // fallback the header used before for its own "no selection yet" case.
  const defaultLeagueId = leagues[0]?.id ?? null

  return (
    <header className="sticky top-0 z-50 border-b border-border-subtle bg-bg/90 backdrop-blur">
      <div className="flex flex-wrap items-center justify-between gap-6 px-6 py-4 sm:px-10">
        <div className="flex flex-wrap items-center gap-6">
          <Link to="/" className="text-text-primary">
            <h1 className="font-display text-xl font-bold">
              OnsideStats<span className="text-accent">.</span>
            </h1>
          </Link>

          <SportSelector />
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
            onClick={() => navigate('/value-bets')}
            className="whitespace-nowrap rounded-pill border border-border-strong bg-transparent px-[18px] py-2.5 text-xs font-bold uppercase tracking-[0.03em] text-text-primary"
          >
            Value Bets
          </button>
          <button
            type="button"
            onClick={() => defaultLeagueId !== null && navigate(`/tabla/${defaultLeagueId}`)}
            disabled={defaultLeagueId === null}
            className="whitespace-nowrap rounded-pill bg-accent px-[18px] py-2.5 text-xs font-bold uppercase tracking-[0.03em] text-bg disabled:opacity-50"
          >
            Ver tabla
          </button>
          <button
            type="button"
            disabled
            title="Próximamente"
            className="whitespace-nowrap rounded-pill border border-border-strong bg-transparent px-[18px] py-2.5 text-xs font-bold uppercase tracking-[0.03em] text-text-muted disabled:opacity-50"
          >
            Login
          </button>
        </div>
      </div>
    </header>
  )
}

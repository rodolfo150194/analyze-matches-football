import { Link, useNavigate } from 'react-router-dom'
import { SyncButton } from '../features/sync/SyncButton'
import { SearchBox } from './SearchBox'
import { SportSelector } from './SportSelector'
import { ThemeToggle } from './ThemeToggle'

export function AppHeader() {
  const navigate = useNavigate()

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
            onClick={() => navigate('/value-bets')}
            className="whitespace-nowrap rounded-pill border border-border-strong bg-transparent px-[18px] py-2.5 text-xs font-bold uppercase tracking-[0.03em] text-text-primary"
          >
            Value Bets
          </button>
          <SyncButton />
          <ThemeToggle />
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

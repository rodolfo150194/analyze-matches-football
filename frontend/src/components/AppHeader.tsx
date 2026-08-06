import { Link, useNavigate } from 'react-router-dom'
import { useLogoutMutation, useSessionQuery } from '../api/auth/queries'
import { SearchBox } from './SearchBox'
import { SportSelector } from './SportSelector'
import { ThemeToggle } from './ThemeToggle'

export function AppHeader() {
  const navigate = useNavigate()
  const sessionQuery = useSessionQuery()
  const logoutMutation = useLogoutMutation()
  const user = sessionQuery.data?.meta?.is_authenticated ? sessionQuery.data.data?.user : undefined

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
          <button
            type="button"
            onClick={() => navigate('/calibracion')}
            className="whitespace-nowrap rounded-pill border border-border-strong bg-transparent px-[18px] py-2.5 text-xs font-bold uppercase tracking-[0.03em] text-text-primary"
          >
            Calibración
          </button>
          <ThemeToggle />
          {user ? (
            <button
              type="button"
              title="Cerrar sesión"
              onClick={() => logoutMutation.mutate()}
              disabled={logoutMutation.isPending}
              className="whitespace-nowrap rounded-pill border border-border-strong bg-transparent px-[18px] py-2.5 text-xs font-bold uppercase tracking-[0.03em] text-text-primary disabled:opacity-50"
            >
              {user.email}
            </button>
          ) : (
            <button
              type="button"
              onClick={() => navigate('/login')}
              className="whitespace-nowrap rounded-pill border border-border-strong bg-transparent px-[18px] py-2.5 text-xs font-bold uppercase tracking-[0.03em] text-text-primary"
            >
              Login
            </button>
          )}
        </div>
      </div>
    </header>
  )
}

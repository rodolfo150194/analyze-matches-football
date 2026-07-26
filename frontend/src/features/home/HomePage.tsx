import { useLayoutEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useLeaguesQuery } from '../../api/leagues'
import { TeamCrest } from '../../components/TeamCrest'
import { fromDateKey, toDateKey } from '../calendario/selectors'
import { CompetitionsSidebar } from './CompetitionsSidebar'
import { DateStrip } from './DateStrip'
import { MatchCard } from './MatchCard'
import { TrendFilter } from './TrendFilter'
import { useMatchTrendsQuery, useMatchesQuery } from './api'
import {
  filterCountryGroupsByTrend,
  groupCompetitionsByCountry,
  groupMatchesByCountryLeague,
  matchStrongTrendBadges,
  matchTrendIndicator,
} from './selectors'
import type { TrendMarketKey } from './types'

function formatLongDate(dateKey: string): string {
  return fromDateKey(dateKey).toLocaleDateString('es-ES', { day: 'numeric', month: 'long' })
}

// Measured (not hardcoded) because the sticky app header wraps to a taller
// two-row layout on narrower widths — a fixed pixel guess would leave a gap
// or an overlap depending on viewport width.
function useHeaderHeight(): number {
  const [height, setHeight] = useState(0)

  useLayoutEffect(() => {
    const header = document.querySelector('header')
    if (!header) return

    const observer = new ResizeObserver(([entry]) => setHeight(entry.contentRect.height))
    observer.observe(header)
    return () => observer.disconnect()
  }, [])

  return height
}

export function HomePage() {
  const navigate = useNavigate()
  const headerHeight = useHeaderHeight()
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone
  const [selectedDate, setSelectedDate] = useState(() => toDateKey(new Date()))
  const isToday = selectedDate === toDateKey(new Date())
  const [activeTrend, setActiveTrend] = useState<TrendMarketKey | null>(null)

  const leaguesQuery = useLeaguesQuery()
  const matchesQuery = useMatchesQuery({ date: selectedDate, tz: timeZone, pageSize: 200 })
  // Always fetched (not just while a trend filter chip is active) — the
  // >=80% "tendencia clara" badge on each MatchCard needs trend data
  // regardless of any active filter.
  const trendsQuery = useMatchTrendsQuery({ date: selectedDate, tz: timeZone })

  const leagues = useMemo(() => leaguesQuery.data?.results ?? [], [leaguesQuery.data])
  const matches = useMemo(() => matchesQuery.data?.results ?? [], [matchesQuery.data])
  const trendsByMatch = useMemo(() => trendsQuery.data ?? {}, [trendsQuery.data])
  const countryGroups = useMemo(
    () => groupMatchesByCountryLeague(matches, leagues),
    [matches, leagues],
  )
  const visibleCountryGroups = useMemo(
    () => filterCountryGroupsByTrend(countryGroups, trendsByMatch, activeTrend),
    [countryGroups, trendsByMatch, activeTrend],
  )
  const allCountryGroups = useMemo(() => groupCompetitionsByCountry(leagues), [leagues])
  const matchCounts = useMemo(() => {
    const counts = new Map<number, number>()
    for (const countryGroup of countryGroups) {
      for (const leagueGroup of countryGroup.leagues) {
        counts.set(leagueGroup.competition.id, leagueGroup.matches.length)
      }
    }
    return counts
  }, [countryGroups])

  const isLoading = leaguesQuery.isLoading || matchesQuery.isLoading
  const isError = leaguesQuery.isError || matchesQuery.isError
  const trendsLoading = activeTrend !== null && trendsQuery.isLoading

  if (isLoading) {
    return (
      <div className="mx-auto max-w-6xl px-6 py-14 sm:px-10">
        <p className="text-sm text-text-secondary">Cargando partidos…</p>
      </div>
    )
  }

  if (isError) {
    return (
      <div className="mx-auto max-w-6xl px-6 py-14 sm:px-10">
        <p className="text-sm text-loss">
          No se pudieron cargar los datos de inicio. Intentá recargar la página.
        </p>
      </div>
    )
  }

  return (
    <div className="w-full">
      <CompetitionsSidebar
        countryGroups={allCountryGroups}
        matchCounts={matchCounts}
        topOffset={headerHeight}
      />

      <div className="px-6 py-10 sm:px-10 sm:py-14 lg:pl-[19rem] lg:pr-10">
        <h2 className="mb-6 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
          {isToday ? 'Partidos de hoy' : `Partidos del ${formatLongDate(selectedDate)}`}
        </h2>

        <DateStrip selectedDate={selectedDate} onSelectDate={setSelectedDate} />

        <TrendFilter activeTrend={activeTrend} onSelectTrend={setActiveTrend} />

        {trendsLoading ? (
          <p className="text-sm text-text-secondary">Cargando tendencias…</p>
        ) : visibleCountryGroups.length === 0 ? (
          <p className="text-sm text-text-secondary">
            {activeTrend !== null
              ? 'Ningún partido cumple esta tendencia hoy.'
              : isToday
                ? 'No hay partidos programados para hoy.'
                : 'No hay partidos programados para este día.'}
          </p>
        ) : (
          <div className="flex flex-col gap-12">
            {visibleCountryGroups.map((countryGroup) => (
              <section key={countryGroup.country}>
                <div className="mb-5 flex items-center gap-2">
                  {countryGroup.countryFlag && (
                    <img src={countryGroup.countryFlag} alt="" className="h-4 w-6 object-contain" />
                  )}
                  <h3 className="font-display text-base font-bold">{countryGroup.country}</h3>
                </div>

                <div className="flex flex-col gap-8">
                  {countryGroup.leagues.map((leagueGroup) => (
                    <div
                      key={leagueGroup.competition.id}
                      id={`liga-${leagueGroup.competition.id}`}
                      className="scroll-mt-24"
                    >
                      <div className="mb-3 flex items-baseline justify-between">
                        <h4 className="flex items-center gap-2 text-sm font-semibold text-text-secondary">
                          <TeamCrest
                            crestUrl={leagueGroup.competition.logo_url}
                            name={leagueGroup.competition.name}
                            className="h-7 w-7 shrink-0 bg-white text-[10px]"
                            padding="p-0"
                            decorative
                          />
                          {leagueGroup.competition.name}
                        </h4>
                        <Link
                          to={`/tabla/${leagueGroup.competition.id}`}
                          className="text-xs font-bold text-accent"
                        >
                          Ver tabla &rarr;
                        </Link>
                      </div>

                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
                        {leagueGroup.matches.map((match) => (
                          <MatchCard
                            key={match.id}
                            match={match}
                            onClick={() => navigate(`/partido/${match.id}`)}
                            trend={
                              activeTrend !== null
                                ? matchTrendIndicator(match, trendsByMatch, activeTrend)
                                : null
                            }
                            badges={matchStrongTrendBadges(match, trendsByMatch)}
                          />
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

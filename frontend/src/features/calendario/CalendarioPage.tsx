import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useLeaguesQuery } from '../../api/leagues'
import { TeamCrest } from '../../components/TeamCrest'
import { DateStrip } from '../home/DateStrip'
import { MatchCard } from '../home/MatchCard'
import { useMatchesQuery } from '../home/api'
import { groupMatchesByCountryLeague } from '../home/selectors'
import { toDateKey } from './selectors'

export function CalendarioPage() {
  const navigate = useNavigate()
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone
  const [selectedDate, setSelectedDate] = useState(() => toDateKey(new Date()))

  const leaguesQuery = useLeaguesQuery()
  const matchesQuery = useMatchesQuery({ date: selectedDate, tz: timeZone, pageSize: 200 })

  const leagues = useMemo(() => leaguesQuery.data?.results ?? [], [leaguesQuery.data])
  const matches = useMemo(() => matchesQuery.data?.results ?? [], [matchesQuery.data])
  const countryGroups = useMemo(
    () => groupMatchesByCountryLeague(matches, leagues),
    [matches, leagues],
  )

  const isLoading = matchesQuery.isLoading
  const isError = matchesQuery.isError

  return (
    <div className="mx-auto max-w-6xl px-6 py-10 sm:px-10 sm:py-14">
      <div className="mb-7 flex flex-wrap items-center justify-between gap-4">
        <h1 className="font-display text-[32px] font-bold tracking-tight">Calendario</h1>
        <input
          type="date"
          value={selectedDate}
          onChange={(e) => setSelectedDate(e.target.value)}
          aria-label="Seleccionar fecha"
          className="rounded-pill border border-border-strong bg-panel px-3.5 py-2.5 text-[13px] text-text-primary outline-none"
        />
      </div>

      <DateStrip selectedDate={selectedDate} onSelectDate={setSelectedDate} />

      {isLoading && <p className="text-sm text-text-secondary">Cargando partidos…</p>}

      {isError && <p className="text-sm text-loss">No se pudieron cargar los partidos.</p>}

      {!isLoading && !isError && countryGroups.length === 0 && (
        <p className="py-10 text-center text-sm text-text-muted">
          No hay partidos programados este día.
        </p>
      )}

      {!isLoading && !isError && countryGroups.length > 0 && (
        <div className="flex flex-col gap-12">
          {countryGroups.map((countryGroup) => (
            <section key={countryGroup.country}>
              <div className="mb-5 flex items-center gap-2">
                {countryGroup.countryFlag && (
                  <img src={countryGroup.countryFlag} alt="" className="h-4 w-6 object-contain" />
                )}
                <h3 className="font-display text-base font-bold">{countryGroup.country}</h3>
              </div>

              <div className="flex flex-col gap-8">
                {countryGroup.leagues.map((leagueGroup) => (
                  <div key={leagueGroup.competition.id}>
                    <div className="mb-3 flex items-baseline justify-between">
                      <h4 className="flex items-center gap-2 text-sm font-semibold text-text-secondary">
                        <TeamCrest
                          crestUrl={leagueGroup.competition.logo_url}
                          name={leagueGroup.competition.name}
                          className="h-5 w-5 shrink-0 bg-white text-[8px]"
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
  )
}

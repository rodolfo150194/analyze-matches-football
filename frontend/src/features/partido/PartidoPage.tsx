import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useLeaguesQuery } from '../../api/leagues'
import { ApiError } from '../../api/client'
import { TeamCrest } from '../../components/TeamCrest'
import { Tabs, type TabDefinition } from '../../components/Tabs'
import { tabButtonId, tabPanelId } from '../../components/tabIds'
import { scoreLabel } from '../home/selectors'
import { useMatchDetailFullQuery } from './api'
import { computeEdges } from './calculator'
import { PredictionCalculator } from './PredictionCalculator'
import { BestPlayers } from './BestPlayers'
import { MomentumChart } from './MomentumChart'
import { ShotMap } from './ShotMap.tsx'
import { HalfTimeSplit } from './HalfTimeSplit'
import { FixtureContext } from './FixtureContext'
import { HeadToHead } from './HeadToHead'
import { MatchInjuries } from './MatchInjuries'
import { PlayerStatsTable } from './PlayerStatsTable'
import { PlayerTrendsTab } from './PlayerTrendsTab'
import { Lineups } from './Lineups'
import { TendenciasTab } from './TendenciasTab'
import { InsightsTab } from './InsightsTab'
import {
  bestBookmakerPrice,
  matchStatRows,
  splitTimelineByHalf,
  statBarPct,
  timelineEntries,
  type StatRow,
} from './selectors'
import type { MatchDetailFull } from './types'
import type { MatchStatus as HomeMatchStatus } from '../home/types'

function fmtPct(value: number): string {
  return `${(value * 100).toFixed(1)}%`
}

function fmtOdds(value: number | null): string | null {
  return value !== null ? value.toFixed(2) : null
}

/**
 * Centered hero-style status line for this screen (distinct from Home's
 * table-row status pill — different granularity/layout, not a duplicate).
 * There is no live-minute field anywhere on `Match` (confirmed by reading
 * `predictions/models.py`), so IN_PLAY shows a plain "EN VIVO" with no
 * minute counter, unlike the design mock's canned "78'".
 */
function statusLabel(match: MatchDetailFull): { text: string; className: string } {
  switch (match.status as HomeMatchStatus) {
    case 'IN_PLAY':
      return { text: 'EN VIVO', className: 'text-accent' }
    case 'FINISHED':
      return { text: 'Finalizado', className: 'text-text-secondary' }
    case 'POSTPONED':
      return { text: 'Aplazado', className: 'text-text-secondary' }
    case 'CANCELLED':
      return { text: 'Cancelado', className: 'text-loss' }
    case 'SCHEDULED':
    default:
      return {
        text: new Date(match.utc_date).toLocaleString('es-ES', {
          weekday: 'short',
          day: '2-digit',
          month: 'short',
          hour: '2-digit',
          minute: '2-digit',
        }),
        className: 'text-info',
      }
  }
}

function StatRowView({ row }: { row: StatRow }) {
  const hasData = row.home !== null && row.away !== null
  const pct = hasData ? statBarPct(row.home as number, row.away as number) : null

  return (
    <div className="mb-4">
      <div className="mb-1.5 flex justify-between text-[13px] font-bold">
        <span>{hasData ? (row.home as number).toFixed(2) : 'N/D'}</span>
        <span className="text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">
          {row.label}
        </span>
        <span>{hasData ? (row.away as number).toFixed(2) : 'N/D'}</span>
      </div>
      {hasData && pct && (
        <div className="flex h-1.5 overflow-hidden rounded-full bg-border-subtle">
          <div className="bg-accent" style={{ width: `${pct.homePct}%` }} />
          <div className="bg-draw" style={{ width: `${pct.awayPct}%` }} />
        </div>
      )}
    </div>
  )
}

type PartidoTabId =
  | 'resumen'
  | 'tendencias'
  | 'playerTrends'
  | 'alineaciones'
  | 'jugadores'
  | 'h2h'
  | 'insights'
  | 'predicciones'

export function PartidoPage() {
  const { matchId: matchIdParam } = useParams<{ matchId: string }>()
  const matchId = matchIdParam ? Number(matchIdParam) : null

  const matchQuery = useMatchDetailFullQuery(matchId)
  const leaguesQuery = useLeaguesQuery()
  const [halfFilter, setHalfFilter] = useState<'all' | 'first' | 'second'>('all')
  const [activeTab, setActiveTab] = useState<PartidoTabId | null>(null)

  const leagueNameById = useMemo(
    () => new Map((leaguesQuery.data?.results ?? []).map((league) => [league.id, league.name])),
    [leaguesQuery.data],
  )

  if (matchQuery.isLoading) {
    return (
      <div className="mx-auto w-full max-w-[90rem] px-6 py-8 sm:px-10">
        <p className="text-sm text-text-secondary">Cargando partido…</p>
      </div>
    )
  }

  if (matchQuery.isError) {
    const notFound = matchQuery.error instanceof ApiError && matchQuery.error.status === 404
    return (
      <div className="mx-auto w-full max-w-[90rem] px-6 py-8 sm:px-10">
        <p className="text-sm text-loss">
          {notFound ? 'Partido no encontrado.' : 'No se pudo cargar el partido.'}
        </p>
      </div>
    )
  }

  const match = matchQuery.data
  if (!match) return null

  const status = statusLabel(match)
  const hasStats = match.status === 'FINISHED' || match.status === 'IN_PLAY'
  const competitionName = leagueNameById.get(match.competition_id) ?? ''

  const timeline = timelineEntries(match.incidents, match.home_team.name, match.away_team.name)
  const { firstHalf, secondHalf } = splitTimelineByHalf(timeline)
  const displayedTimeline =
    halfFilter === 'first' ? firstHalf : halfFilter === 'second' ? secondHalf : timeline

  const model = match.prediction
    ? {
        home: match.prediction.prob_home,
        draw: match.prediction.prob_draw,
        away: match.prediction.prob_away,
      }
    : null
  const edges = match.odds && model ? computeEdges(match.odds, model) : null
  const bestLabel = { home: match.home_team.name, draw: 'Empate', away: match.away_team.name }

  const tabs: TabDefinition[] = [
    ...(hasStats ? [{ id: 'resumen', label: 'Resumen' }] : []),
    { id: 'tendencias', label: 'Tendencias' },
    { id: 'playerTrends', label: 'Tendencias jugadores' },
    ...(match.advanced_data.lineups ? [{ id: 'alineaciones', label: 'Alineaciones' }] : []),
    ...(hasStats ? [{ id: 'jugadores', label: 'Jugadores' }] : []),
    { id: 'h2h', label: 'H2H' },
    { id: 'insights', label: 'Insights' },
    { id: 'predicciones', label: 'Predicciones' },
  ]
  const resolvedTab: PartidoTabId = activeTab ?? (hasStats ? 'resumen' : 'tendencias')

  return (
    <div className="mx-auto w-full max-w-[90rem] px-6 py-5 sm:px-10 sm:py-6">
      <Link to="/" className="mb-4 inline-block text-sm text-text-secondary">
        &larr; Volver
      </Link>

      {/* Compact score banner: the status/competition/venue meta line sits
          on top of the team names + score inside one card, so the tabs and
          the tab content start high in the viewport instead of after three
          stacked centered blocks. */}
      <div className="mb-5 overflow-hidden rounded-card border border-border-subtle bg-panel">
        <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1 border-b border-border-subtle px-5 py-2.5">
          <span className={`text-[11px] font-bold uppercase tracking-[0.06em] ${status.className}`}>
            {status.text}
          </span>
          {competitionName && (
            <span className="text-xs text-text-secondary">{competitionName}</span>
          )}
          {(match.venue || match.referee) && (
            <span className="text-[11px] text-text-muted">
              {[match.venue, match.referee].filter(Boolean).join(' · ')}
            </span>
          )}
        </div>

        <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-3 px-5 py-4 sm:gap-6 sm:py-5">
          <div className="flex min-w-0 items-center justify-end gap-2 text-right sm:gap-4">
            <span className="truncate font-display text-sm font-semibold sm:text-xl">
              {match.home_team.name}
            </span>
            <TeamCrest
              crestUrl={match.home_team.crest_url}
              name={match.home_team.name}
              className="h-8 w-8 shrink-0 text-sm sm:h-12 sm:w-12 sm:text-base"
            />
          </div>
          <div className="whitespace-nowrap font-display text-2xl font-bold tracking-tight sm:text-4xl">
            {scoreLabel(match)}
          </div>
          <div className="flex min-w-0 items-center gap-2 sm:gap-4">
            <TeamCrest
              crestUrl={match.away_team.crest_url}
              name={match.away_team.name}
              className="h-8 w-8 shrink-0 text-sm sm:h-12 sm:w-12 sm:text-base"
            />
            <span className="truncate font-display text-sm font-semibold sm:text-xl">
              {match.away_team.name}
            </span>
          </div>
        </div>
      </div>

      {match.half_time && (
        <div className="mx-auto w-full max-w-3xl">
          <HalfTimeSplit halfTime={match.half_time} />
        </div>
      )}

      <div className="mb-5">
        <Tabs tabs={tabs} activeId={resolvedTab} onChange={(id) => setActiveTab(id as PartidoTabId)} idPrefix="partido" />
      </div>

      <div role="tabpanel" id={tabPanelId('partido', resolvedTab)} aria-labelledby={tabButtonId('partido', resolvedTab)}>
        {resolvedTab === 'resumen' && hasStats && (
          <>
            <div className="mb-6 grid gap-6 lg:grid-cols-2 lg:items-start">
              <div className="rounded-card border border-border-subtle bg-panel px-6 py-5">
                <h2 className="mb-4 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
                  Estadísticas
                </h2>
                {matchStatRows(match).map((row) => (
                  <StatRowView key={row.label} row={row} />
                ))}
              </div>

              <div>
                <div className="mb-5 flex flex-wrap items-center justify-between gap-2">
                  <h2 className="font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
                    Cronología
                  </h2>
                  <div className="flex gap-2">
                    {(
                      [
                        ['all', 'Todo'],
                        ['first', '1er tiempo'],
                        ['second', '2do tiempo'],
                      ] as const
                    ).map(([value, label]) => (
                      <button
                        key={value}
                        type="button"
                        onClick={() => setHalfFilter(value)}
                        aria-pressed={halfFilter === value}
                        className={`rounded-pill border px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.04em] ${
                          halfFilter === value
                            ? 'border-accent bg-accent text-bg'
                            : 'border-border-subtle text-text-secondary'
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
                {timeline.length === 0 ? (
                  <p className="text-sm text-text-secondary">No hay eventos registrados.</p>
                ) : displayedTimeline.length === 0 ? (
                  <p className="text-sm text-text-secondary">No hay eventos en este tiempo.</p>
                ) : (
                  <div className="flex flex-col">
                    {displayedTimeline.map((entry) => (
                      <div
                        key={entry.key}
                        className="grid grid-cols-[44px_1fr] gap-4 border-b border-border-subtle py-3.5"
                      >
                        <span className="font-display text-[13px] font-bold text-text-muted">
                          {entry.minuteLabel}
                        </span>
                        <span className="text-sm">
                          <span className={`font-bold ${entry.iconClassName}`}>{entry.icon}</span>{' '}
                          {entry.text}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>

            <div className="mx-auto w-full max-w-5xl">
              <div className="grid gap-6 lg:grid-cols-2 lg:items-start">
                {match.advanced_data.best_players && (
                  <BestPlayers
                    bestPlayers={match.advanced_data.best_players}
                    homeTeamName={match.home_team.name}
                    awayTeamName={match.away_team.name}
                  />
                )}
                {match.advanced_data.momentum_graph && (
                  <MomentumChart
                    momentum={match.advanced_data.momentum_graph}
                    homeTeamShort={match.home_team.tla}
                    awayTeamShort={match.away_team.tla}
                  />
                )}
              </div>
            </div>

            {match.advanced_data.shotmap_data && (
              <div className="mx-auto w-full max-w-5xl">
                <ShotMap
                  shotmapData={match.advanced_data.shotmap_data}
                  homeTeamShort={match.home_team.tla}
                  awayTeamShort={match.away_team.tla}
                />
              </div>
            )}
          </>
        )}

        {resolvedTab === 'tendencias' && (
          <TendenciasTab matchId={match.id} homeTeam={match.home_team} awayTeam={match.away_team} />
        )}

        {resolvedTab === 'playerTrends' && (
          <PlayerTrendsTab matchId={match.id} homeTeam={match.home_team} awayTeam={match.away_team} />
        )}

        {resolvedTab === 'alineaciones' && match.advanced_data.lineups && (
          <Lineups
            lineups={match.advanced_data.lineups}
            homeTeamName={match.home_team.name}
            awayTeamName={match.away_team.name}
          />
        )}

        {resolvedTab === 'jugadores' && hasStats && (
          <PlayerStatsTable
            playerStats={match.player_stats}
            homeTeamName={match.home_team.name}
            awayTeamName={match.away_team.name}
          />
        )}

        {resolvedTab === 'h2h' && (
          <>
            <div className="mb-6 grid gap-6 lg:grid-cols-2 lg:items-start">
              <FixtureContext
                fixtureContext={match.fixture_context}
                homeTeam={match.home_team}
                awayTeam={match.away_team}
              />
              <MatchInjuries injuries={match.injuries} homeTeam={match.home_team} awayTeam={match.away_team} />
            </div>
            <div className="mx-auto w-full max-w-3xl">
              <HeadToHead headToHead={match.head_to_head} homeTeam={match.home_team} awayTeam={match.away_team} />
            </div>
          </>
        )}

        {resolvedTab === 'insights' && (
          <InsightsTab matchId={match.id} homeTeam={match.home_team} awayTeam={match.away_team} />
        )}

        {resolvedTab === 'predicciones' && (
          <>
            <div className="mx-auto w-full max-w-5xl">
              <div className="mb-6 rounded-card border border-border-strong bg-panel px-6 py-5">
                <div className="mb-5 flex flex-wrap items-center justify-between gap-2">
                  <h2 className="font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
                    Cuotas & valor del modelo
                  </h2>
                  {edges && (
                    <span className="rounded-pill bg-accent px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.04em] text-bg">
                      {edges.bestEdge > 0 ? `Valor: ${bestLabel[edges.bestKey]}` : 'Sin valor claro'}
                    </span>
                  )}
                </div>
                <div className="grid grid-cols-3 gap-4">
                  <OddsCard
                    label={`1 · ${match.home_team.name}`}
                    marketPct={match.odds ? fmtPct(match.odds.home) : 'N/D'}
                    modelPct={model ? fmtPct(model.home) : 'N/D'}
                    bookmakerPrice={
                      match.bookmaker_odds ? fmtOdds(bestBookmakerPrice(match.bookmaker_odds, 'home')) : null
                    }
                  />
                  <OddsCard
                    label="X · Empate"
                    marketPct={match.odds ? fmtPct(match.odds.draw) : 'N/D'}
                    modelPct={model ? fmtPct(model.draw) : 'N/D'}
                    bookmakerPrice={
                      match.bookmaker_odds ? fmtOdds(bestBookmakerPrice(match.bookmaker_odds, 'draw')) : null
                    }
                  />
                  <OddsCard
                    label={`2 · ${match.away_team.name}`}
                    marketPct={match.odds ? fmtPct(match.odds.away) : 'N/D'}
                    modelPct={model ? fmtPct(model.away) : 'N/D'}
                    bookmakerPrice={
                      match.bookmaker_odds ? fmtOdds(bestBookmakerPrice(match.bookmaker_odds, 'away')) : null
                    }
                  />
                </div>
              </div>

              <PredictionCalculator
                key={matchId}
                homeTeamName={match.home_team.name}
                awayTeamName={match.away_team.name}
                odds={match.odds}
                prediction={match.prediction}
              />
            </div>
          </>
        )}
      </div>
    </div>
  )
}

function OddsCard({
  label,
  marketPct,
  modelPct,
  bookmakerPrice,
}: {
  label: string
  marketPct: string
  modelPct: string
  bookmakerPrice?: string | null
}) {
  return (
    <div className="rounded-card border border-border-subtle p-4 text-center">
      <div className="mb-1.5 text-[11px] text-text-muted">{label}</div>
      <div className="font-display text-xl font-bold">{marketPct}</div>
      <div className="mt-1 text-[11px] text-text-secondary">Modelo {modelPct}</div>
      {bookmakerPrice && (
        <div className="mt-1 text-[11px] text-text-secondary">Cuota {bookmakerPrice}</div>
      )}
    </div>
  )
}

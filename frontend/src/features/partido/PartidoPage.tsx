import { useMemo } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useLeaguesQuery } from '../../api/leagues'
import { ApiError } from '../../api/client'
import { getInitials } from '../../components/initials'
import { scoreLabel } from '../home/selectors'
import { useMatchDetailFullQuery } from './api'
import { computeEdges } from './calculator'
import { PredictionCalculator } from './PredictionCalculator'
import { matchStatRows, prepartidoRows, statBarPct, timelineEntries, type StatRow } from './selectors'
import type { MatchDetailFull } from './types'
import type { MatchStatus as HomeMatchStatus } from '../home/types'

function fmtPct(value: number): string {
  return `${(value * 100).toFixed(1)}%`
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

export function PartidoPage() {
  const { matchId: matchIdParam } = useParams<{ matchId: string }>()
  const matchId = matchIdParam ? Number(matchIdParam) : null

  const matchQuery = useMatchDetailFullQuery(matchId)
  const leaguesQuery = useLeaguesQuery()

  const leagueNameById = useMemo(
    () => new Map((leaguesQuery.data?.results ?? []).map((league) => [league.id, league.name])),
    [leaguesQuery.data],
  )

  if (matchQuery.isLoading) {
    return (
      <div className="mx-auto max-w-4xl px-6 py-14 sm:px-10">
        <p className="text-sm text-text-secondary">Cargando partido…</p>
      </div>
    )
  }

  if (matchQuery.isError) {
    const notFound = matchQuery.error instanceof ApiError && matchQuery.error.status === 404
    return (
      <div className="mx-auto max-w-4xl px-6 py-14 sm:px-10">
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

  const model = match.prediction
    ? {
        home: match.prediction.prob_home,
        draw: match.prediction.prob_draw,
        away: match.prediction.prob_away,
      }
    : null
  const edges = match.odds && model ? computeEdges(match.odds, model) : null
  const bestLabel = { home: match.home_team.name, draw: 'Empate', away: match.away_team.name }

  return (
    <div className="mx-auto max-w-4xl px-6 py-10 sm:px-10 sm:py-14">
      <Link to="/" className="mb-6 inline-block text-sm text-text-secondary">
        &larr; Volver
      </Link>

      <div className="mb-8 text-center">
        <div className={`text-xs font-bold uppercase tracking-[0.06em] ${status.className}`}>
          {status.text}
        </div>
        {competitionName && (
          <div className="mt-1.5 text-[13px] text-text-secondary">{competitionName}</div>
        )}
      </div>

      <div className="mb-10 grid grid-cols-[1fr_auto_1fr] items-center gap-8">
        <div className="flex items-center justify-end gap-5 text-right">
          <span className="font-display text-2xl font-semibold">{match.home_team.name}</span>
          <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-full border border-border-strong bg-panel font-display text-lg font-bold text-accent">
            {getInitials(match.home_team.name)}
          </span>
        </div>
        <div className="whitespace-nowrap font-display text-5xl font-bold tracking-tight">
          {scoreLabel(match)}
        </div>
        <div className="flex items-center gap-5">
          <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-full border border-border-strong bg-panel font-display text-lg font-bold text-accent">
            {getInitials(match.away_team.name)}
          </span>
          <span className="font-display text-2xl font-semibold">{match.away_team.name}</span>
        </div>
      </div>

      {hasStats ? (
        <>
          <div className="mb-10 rounded-card border border-border-subtle bg-panel p-8">
            <h2 className="mb-6 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
              Estadísticas
            </h2>
            {matchStatRows(match).map((row) => (
              <StatRowView key={row.label} row={row} />
            ))}
          </div>

          <div className="mb-10">
            <h2 className="mb-5 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
              Cronología
            </h2>
            {timeline.length === 0 ? (
              <p className="text-sm text-text-secondary">No hay eventos registrados.</p>
            ) : (
              <div className="flex flex-col">
                {timeline.map((entry) => (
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
        </>
      ) : (
        <div className="mb-10 rounded-card border border-border-subtle bg-panel p-8">
          <h2 className="mb-6 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
            Prepartido
          </h2>
          {/* `/api/matches/:id/` has no per-team season aggregate (points,
              goals/partido) — that lives in `/api/teams/:id/`'s
              `TeamStats`, a different endpoint this screen deliberately
              doesn't fetch (out of scope for this batch). Rows are
              honestly N/D rather than fabricated. */}
          {prepartidoRows().map((row) => (
            <StatRowView key={row.label} row={row} />
          ))}
        </div>
      )}

      <div className="mb-6 rounded-card border border-border-strong bg-panel p-7">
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
          />
          <OddsCard
            label="X · Empate"
            marketPct={match.odds ? fmtPct(match.odds.draw) : 'N/D'}
            modelPct={model ? fmtPct(model.draw) : 'N/D'}
          />
          <OddsCard
            label={`2 · ${match.away_team.name}`}
            marketPct={match.odds ? fmtPct(match.odds.away) : 'N/D'}
            modelPct={model ? fmtPct(model.away) : 'N/D'}
          />
        </div>
        {/* `MatchDetailSerializer.get_odds` only ever returns the already
            de-vigged `fair_probs_1x2` — never the raw bookmaker decimal
            odds (`pinnacle_home`/`b365_home`/etc. exist on the
            `MatchOdds`/`MatchOddsApiFootball` models but are never
            serialized). The primary figure above is therefore the fair
            market PROBABILITY, not a decimal odds price — documented gap
            for a future batch that would need to add those raw fields to
            the serializer. */}
      </div>

      <PredictionCalculator
        key={matchId}
        homeTeamName={match.home_team.name}
        awayTeamName={match.away_team.name}
        odds={match.odds}
        prediction={match.prediction}
      />
    </div>
  )
}

function OddsCard({ label, marketPct, modelPct }: { label: string; marketPct: string; modelPct: string }) {
  return (
    <div className="rounded-card border border-border-subtle p-4 text-center">
      <div className="mb-1.5 text-[11px] text-text-muted">{label}</div>
      <div className="font-display text-xl font-bold">{marketPct}</div>
      <div className="mt-1 text-[11px] text-text-secondary">Modelo {modelPct}</div>
    </div>
  )
}

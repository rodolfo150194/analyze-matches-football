import { TeamCrest } from '../../components/TeamCrest'
import { statusLabel } from './selectors'
import type { MatchTrendBadge, MatchTrendIndicator } from './selectors'
import type { MatchListItem } from './types'

/**
 * Match card shared by Home and Calendario — both render today's (or a
 * selected day's) matches grouped País -> Liga in the same 3-col grid.
 *
 * `trend` is only passed while a trend filter chip is active — it renders
 * the amber ("both teams") / dark ("just one team") dot next to the status
 * label, matching `TrendFilter`'s legend.
 *
 * `badge` is independent of any active filter — it flags the single
 * strongest market (>= 80% hit-rate) for this match, if any, via
 * `matchStrongTrendBadge`.
 */
export function MatchCard({
  match,
  onClick,
  trend,
  badge,
}: {
  match: MatchListItem
  onClick: () => void
  trend?: MatchTrendIndicator | null
  badge?: MatchTrendBadge | null
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={`Ver partido ${match.home_team.name} vs ${match.away_team.name}`}
      className="flex flex-col gap-3 rounded-card border border-border-subtle bg-panel-alt p-4 text-left hover:border-border-strong hover:bg-row-hover"
    >
      <span className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-2">
          <span
            className={`text-xs font-bold uppercase tracking-[0.04em] ${statusLabel(match).className}`}
          >
            {statusLabel(match).text}
          </span>
          {trend && (
            <span
              aria-label={trend.both ? 'Ambos equipos con tendencia' : 'Solo un equipo con tendencia'}
              title={trend.both ? 'Ambos equipos con tendencia' : 'Solo un equipo con tendencia'}
              className={`h-2 w-2 rounded-full ${trend.both ? 'bg-amber' : 'bg-text-muted'}`}
            />
          )}
        </span>
        {badge && (
          <span
            title={`Tendencia clara: ${badge.label} en ${Math.round(badge.rate * 100)}% de los últimos partidos`}
            className="rounded-pill bg-amber/15 px-2 py-0.5 text-[10px] font-bold uppercase tracking-[0.03em] text-amber"
          >
            {badge.label} {Math.round(badge.rate * 100)}%
          </span>
        )}
      </span>
      <span className="flex flex-col gap-2">
        <span className="flex items-center justify-between gap-3 text-sm font-semibold">
          <span className="flex min-w-0 items-center gap-2">
            <TeamCrest
              crestUrl={match.home_team.crest_url}
              name={match.home_team.name}
              className="h-5 w-5 shrink-0 bg-white text-[9px]"
              padding="p-0"
              textColor="text-bg"
            />
            <span className="truncate">{match.home_team.name}</span>
          </span>
          <span className="font-display shrink-0">{match.home_score ?? '-'}</span>
        </span>
        <span className="flex items-center justify-between gap-3 text-sm font-semibold">
          <span className="flex min-w-0 items-center gap-2">
            <TeamCrest
              crestUrl={match.away_team.crest_url}
              name={match.away_team.name}
              className="h-5 w-5 shrink-0 bg-white text-[9px]"
              padding="p-0"
              textColor="text-bg"
            />
            <span className="truncate">{match.away_team.name}</span>
          </span>
          <span className="font-display shrink-0">{match.away_score ?? '-'}</span>
        </span>
      </span>
    </button>
  )
}

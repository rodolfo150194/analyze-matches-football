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
 * `badges` is independent of any active filter — it flags every market
 * clearing the 80% hit-rate bar for this match, if any, via
 * `matchStrongTrendBadges`.
 */
export function MatchCard({
  match,
  onClick,
  trend,
  badges,
}: {
  match: MatchListItem
  onClick: () => void
  trend?: MatchTrendIndicator | null
  badges?: MatchTrendBadge[]
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={`Ver partido ${match.home_team.name} vs ${match.away_team.name}`}
      className="flex flex-col gap-3 rounded-card border border-border-subtle bg-panel-alt p-4 text-left hover:border-border-strong hover:bg-row-hover"
    >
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
      <span className="flex items-center justify-between gap-2">
        <span className="flex min-w-0 flex-1 items-center gap-2">
          <TeamCrest
            crestUrl={match.home_team.crest_url}
            name={match.home_team.name}
            className="h-5 w-5 shrink-0 bg-white text-[9px]"
            padding="p-0"
            textColor="text-bg"
          />
          <span className="truncate text-sm font-semibold">{match.home_team.name}</span>
        </span>
        {match.status === 'SCHEDULED' ? (
          <span className="shrink-0 text-xs font-bold text-text-muted">VS</span>
        ) : (
          <span className="font-display shrink-0 text-sm font-semibold">
            {match.home_score ?? '-'} - {match.away_score ?? '-'}
          </span>
        )}
        <span className="flex min-w-0 flex-1 items-center justify-end gap-2 text-right">
          <span className="truncate text-sm font-semibold">{match.away_team.name}</span>
          <TeamCrest
            crestUrl={match.away_team.crest_url}
            name={match.away_team.name}
            className="h-5 w-5 shrink-0 bg-white text-[9px]"
            padding="p-0"
            textColor="text-bg"
          />
        </span>
      </span>
      {badges && badges.length > 0 && (
        <span className="flex flex-wrap gap-1.5 border-t border-border-subtle pt-3">
          {badges.map((badge) => (
            <span
              key={badge.label}
              title={`Tendencia clara: ${badge.label} en ${Math.round(badge.rate * 100)}% de los últimos partidos`}
              className="rounded-pill bg-amber/15 px-2 py-0.5 text-[10px] font-bold uppercase tracking-[0.03em] text-amber"
            >
              {badge.label} {Math.round(badge.rate * 100)}%
            </span>
          ))}
        </span>
      )}
    </button>
  )
}

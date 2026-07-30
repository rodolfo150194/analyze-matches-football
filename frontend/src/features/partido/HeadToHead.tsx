import type { HeadToHead as HeadToHeadData } from './types'
import type { TeamMini } from '../home/types'

interface HeadToHeadProps {
  headToHead: HeadToHeadData
  homeTeam: TeamMini
  awayTeam: TeamMini
}

/**
 * Renders whenever there is at least one prior meeting — useful pre-match
 * too (not gated behind `hasStats`), unlike Estadísticas/Cronología which
 * only make sense once a match has actually been played.
 */
export function HeadToHead({ headToHead, homeTeam, awayTeam }: HeadToHeadProps) {
  if (headToHead.total === 0) return null

  return (
    <div className="mb-10 rounded-card border border-border-subtle bg-panel p-8">
      <h2 className="mb-6 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
        Historial de enfrentamientos
      </h2>

      <div className="mb-6 flex items-center justify-center gap-8 text-center">
        <div>
          <div className="font-display text-2xl font-bold text-accent">{headToHead.home_wins}</div>
          <div className="text-[11px] uppercase tracking-wide text-text-muted">{homeTeam.name}</div>
        </div>
        <div>
          <div className="font-display text-2xl font-bold">{headToHead.draws}</div>
          <div className="text-[11px] uppercase tracking-wide text-text-muted">Empates</div>
        </div>
        <div>
          <div className="font-display text-2xl font-bold text-draw">{headToHead.away_wins}</div>
          <div className="text-[11px] uppercase tracking-wide text-text-muted">{awayTeam.name}</div>
        </div>
      </div>

      <p className="mb-4 text-[11px] text-text-muted">
        últimos {headToHead.recent.length} de {headToHead.total}
      </p>

      <div className="flex flex-col">
        {headToHead.recent.map((meeting) => {
          const meetingHomeName = meeting.home_team_id === homeTeam.id ? homeTeam.name : awayTeam.name
          const meetingAwayName = meeting.away_team_id === homeTeam.id ? homeTeam.name : awayTeam.name
          return (
            <div
              key={meeting.key}
              className="grid grid-cols-[1fr_auto_1fr] items-center gap-3 border-b border-border-subtle py-3 text-sm"
            >
              <span className="text-right text-text-secondary">{meetingHomeName}</span>
              <span className="font-display font-bold">
                {meeting.home_score ?? '-'} – {meeting.away_score ?? '-'}
              </span>
              <span className="text-text-secondary">{meetingAwayName}</span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

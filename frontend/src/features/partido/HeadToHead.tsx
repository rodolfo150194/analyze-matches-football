import { useState } from 'react'
import { Modal } from '../../components/Modal'
import type { HeadToHead as HeadToHeadData, HeadToHeadMeeting } from './types'
import type { TeamMini } from '../home/types'

interface HeadToHeadProps {
  headToHead: HeadToHeadData
  homeTeam: TeamMini
  awayTeam: TeamMini
}

/** Meetings shown inline before the "Ver historial completo" modal takes over. */
const INLINE_MEETINGS = 4

function MeetingRow({
  meeting,
  homeTeam,
  awayTeam,
}: {
  meeting: HeadToHeadMeeting
  homeTeam: TeamMini
  awayTeam: TeamMini
}) {
  const homeName = meeting.home_team_id === homeTeam.id ? homeTeam.name : awayTeam.name
  const awayName = meeting.away_team_id === homeTeam.id ? homeTeam.name : awayTeam.name

  return (
    <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-3 border-b border-border-subtle py-3 text-sm">
      <span className="text-right text-text-secondary">{homeName}</span>
      <span className="whitespace-nowrap font-display font-bold">
        {meeting.home_score ?? '-'} – {meeting.away_score ?? '-'}
      </span>
      <span className="text-text-secondary">{awayName}</span>
    </div>
  )
}

/**
 * Renders whenever there is at least one prior meeting — useful pre-match
 * too (not gated behind `hasStats`), unlike Estadísticas/Cronología which
 * only make sense once a match has actually been played. The meeting list is
 * condensed inline; "Ver historial completo" opens the full list in a modal.
 */
export function HeadToHead({ headToHead, homeTeam, awayTeam }: HeadToHeadProps) {
  const [showAll, setShowAll] = useState(false)

  if (headToHead.total === 0) return null

  const hasMore = headToHead.recent.length > INLINE_MEETINGS
  const visible = showAll ? headToHead.recent : headToHead.recent.slice(0, INLINE_MEETINGS)

  return (
    <div className="rounded-card border border-border-subtle bg-panel px-6 py-5">
      <h2 className="mb-4 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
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
        {visible.map((meeting) => (
          <MeetingRow key={meeting.key} meeting={meeting} homeTeam={homeTeam} awayTeam={awayTeam} />
        ))}
      </div>

      {hasMore && !showAll && (
        <button
          type="button"
          onClick={() => setShowAll(true)}
          className="mt-4 text-[11px] font-bold text-accent transition-colors hover:text-text-primary"
        >
          Ver historial completo &rarr;
        </button>
      )}

      {showAll && (
        <Modal title="Historial de enfrentamientos" onClose={() => setShowAll(false)}>
          <div className="px-2">
            {headToHead.recent.map((meeting) => (
              <MeetingRow key={meeting.key} meeting={meeting} homeTeam={homeTeam} awayTeam={awayTeam} />
            ))}
          </div>
        </Modal>
      )}
    </div>
  )
}

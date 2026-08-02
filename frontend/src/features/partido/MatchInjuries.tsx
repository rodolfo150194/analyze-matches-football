import type { MatchInjuries as MatchInjuriesData, MatchInjuryEntry } from './types'
import type { TeamMini } from '../home/types'

interface MatchInjuriesProps {
  injuries: MatchInjuriesData | null
  homeTeam: TeamMini
  awayTeam: TeamMini
}

export function injuryBadge(injuryType: string): { label: string; className: string } {
  if (injuryType === 'Missing Fixture') return { label: 'Baja', className: 'text-loss' }
  if (injuryType === 'Questionable') return { label: 'Duda', className: 'text-amber' }
  return { label: injuryType, className: 'text-text-muted' }
}

function InjuryRow({ entry }: { entry: MatchInjuryEntry }) {
  const badge = injuryBadge(entry.injury_type)
  return (
    <div className="flex flex-col gap-0.5 border-b border-border-subtle py-2 last:border-b-0">
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-semibold text-text-secondary">{entry.player_name}</span>
        <span className={`text-[10px] font-bold uppercase tracking-[0.04em] ${badge.className}`}>{badge.label}</span>
      </div>
      {entry.reason && <p className="text-[11px] text-text-muted">{entry.reason}</p>}
    </div>
  )
}

function TeamInjuryColumn({ label, entries }: { label: string; entries: MatchInjuryEntry[] }) {
  return (
    <div className="flex flex-col gap-3">
      <span className="text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">{label}</span>
      {entries.length === 0 ? (
        <p className="text-sm text-text-secondary">Sin bajas</p>
      ) : (
        <div className="flex flex-col">
          {entries.map((entry) => (
            <InjuryRow key={`${entry.player_id ?? entry.player_name}-${entry.injury_type}`} entry={entry} />
          ))}
        </div>
      )}
    </div>
  )
}

/**
 * Absences panel — sibling of `<FixtureContext>`/`<HeadToHead>` in
 * `PartidoPage.tsx`'s h2h tab, rendered between the two (design D6):
 * `HeadToHead` early-returns `null` on first-ever meetings, which would hide
 * a nested panel exactly when absences matter most. `null` whenever
 * `injuries` is `null` (non-SCHEDULED matches, per backend's `get_injuries`).
 */
export function MatchInjuries({ injuries, homeTeam, awayTeam }: MatchInjuriesProps) {
  if (injuries === null) return null

  const bothEmpty = injuries.home.length === 0 && injuries.away.length === 0

  return (
    <div className="rounded-card border border-border-subtle bg-panel px-6 py-5">
      <h2 className="mb-4 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
        Bajas y dudas
      </h2>
      {bothEmpty && (
        <div className="mb-6 text-center">
          <p className="text-sm font-semibold text-text-secondary">
            {injuries.synced_at === null ? 'Sin datos de bajas todavía' : 'Sin bajas reportadas'}
          </p>
          <p className="text-[11px] text-text-muted">
            {injuries.synced_at === null
              ? 'Se consultan desde 3 días antes del partido.'
              : 'Ambos planteles disponibles en la última consulta.'}
          </p>
        </div>
      )}
      <div className="grid grid-cols-2 gap-6">
        <TeamInjuryColumn label={homeTeam.name} entries={injuries.home} />
        <TeamInjuryColumn label={awayTeam.name} entries={injuries.away} />
      </div>
    </div>
  )
}

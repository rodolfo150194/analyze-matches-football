import type { LineupPlayer, LineupsBySide } from './types'

interface LineupsProps {
  lineups: LineupsBySide
  homeTeamName: string
  awayTeamName: string
}

function LineupColumn({ teamName, players }: { teamName: string; players: LineupPlayer[] }) {
  const starters = players.filter((player) => player.started)
  const substitutes = players.filter((player) => !player.started)

  return (
    <div>
      <h3 className="mb-3 truncate text-[13px] font-semibold text-text-secondary">{teamName}</h3>

      <p className="mb-2 text-[11px] font-bold uppercase tracking-[0.04em] text-text-muted">Titulares</p>
      <ul className="mb-4 flex flex-col gap-1.5">
        {starters.map((player, index) => (
          <li key={`${player.player_api_id ?? player.player_name}-${index}`} className="flex gap-2 text-[13px]">
            <span className="w-5 shrink-0 text-right text-text-muted">{player.shirt_number ?? '—'}</span>
            <span className="flex-1">{player.player_name ?? 'Desconocido'}</span>
            <span className="text-text-muted">{player.position}</span>
          </li>
        ))}
      </ul>

      <p className="mb-2 text-[11px] font-bold uppercase tracking-[0.04em] text-text-muted">Suplentes</p>
      <ul className="flex flex-col gap-1.5">
        {substitutes.map((player, index) => (
          <li key={`${player.player_api_id ?? player.player_name}-${index}`} className="flex gap-2 text-[13px] text-text-secondary">
            <span className="w-5 shrink-0 text-right text-text-muted">{player.shirt_number ?? '—'}</span>
            <span className="flex-1">{player.player_name ?? 'Desconocido'}</span>
            <span className="text-text-muted">{player.position}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function Lineups({ lineups, homeTeamName, awayTeamName }: LineupsProps) {
  if (lineups.home.length === 0 && lineups.away.length === 0) return null

  return (
    <div className="mb-6 rounded-card border border-border-subtle bg-panel px-6 py-5">
      <h2 className="mb-4 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
        Alineaciones
      </h2>
      <div className="grid grid-cols-1 gap-8 sm:grid-cols-2">
        <LineupColumn teamName={homeTeamName} players={lineups.home} />
        <LineupColumn teamName={awayTeamName} players={lineups.away} />
      </div>
    </div>
  )
}

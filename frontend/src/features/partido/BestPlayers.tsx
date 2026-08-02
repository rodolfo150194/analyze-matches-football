import type { BestPlayers as BestPlayersData } from './types'

interface BestPlayersProps {
  bestPlayers: BestPlayersData
  homeTeamName: string
  awayTeamName: string
}

function PlayerCard({
  side,
  teamName,
  name,
  position,
  value,
}: {
  side: 'home' | 'away'
  teamName: string
  name: string
  position: string
  value?: number | string
}) {
  const accentBorder = side === 'home' ? 'border-l-2 border-accent' : 'border-l-2 border-draw'
  const teamLabelColor = side === 'home' ? 'text-accent' : 'text-text-secondary'
  const pillColor = side === 'home' ? 'bg-accent text-bg' : 'bg-draw text-text-primary'

  return (
    <div className={`rounded-card border border-border-subtle bg-panel-alt p-5 ${accentBorder}`}>
      <div className={`text-[11px] uppercase tracking-wide ${teamLabelColor}`}>{teamName}</div>
      <div className="mt-1 font-display text-base font-semibold">{name}</div>
      <div className="text-[11px] text-text-secondary">{position}</div>
      {value !== undefined && (
        <span className={`mt-2 inline-block rounded-pill px-2.5 py-1 text-[11px] font-bold ${pillColor}`}>
          {value}
        </span>
      )}
    </div>
  )
}

export function BestPlayers({ bestPlayers, homeTeamName, awayTeamName }: BestPlayersProps) {
  const home = bestPlayers.bestHomeTeamPlayer
  const away = bestPlayers.bestAwayTeamPlayer

  if (!home && !away) return null

  return (
    <div className="mb-6 rounded-card border border-border-subtle bg-panel px-6 py-5">
      <h2 className="mb-4 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
        Mejores jugadores
      </h2>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        {home && (
          <PlayerCard
            side="home"
            teamName={homeTeamName}
            name={home.player.name}
            position={home.player.position}
            value={home.value}
          />
        )}
        {away && (
          <PlayerCard
            side="away"
            teamName={awayTeamName}
            name={away.player.name}
            position={away.player.position}
            value={away.value}
          />
        )}
      </div>
    </div>
  )
}

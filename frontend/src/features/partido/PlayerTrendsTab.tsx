import { useMatchPlayerTrendsQuery } from './api'
import { PlayerTrendCard } from './PlayerTrendCard'
import type { TeamMini } from '../home/types'
import type { PlayerTrend } from './types'

const TOP_N = 5

function TeamPlayerTrendsColumn({ team, players }: { team: TeamMini; players: PlayerTrend[] }) {
  return (
    <div className="flex flex-col gap-4">
      <h3 className="font-display text-sm font-semibold">{team.name}</h3>
      {players.length === 0 ? (
        <p className="text-sm text-text-secondary">Datos insuficientes para mostrar jugadores.</p>
      ) : (
        <>
          <div className="flex flex-col gap-3">
            {players.map((player) => (
              <PlayerTrendCard key={player.player_id} player={player} />
            ))}
          </div>
          {players.length < TOP_N && (
            <p className="text-[11px] text-text-muted">
              Datos insuficientes para completar el top {TOP_N} ({players.length} de {TOP_N} jugadores elegibles).
            </p>
          )}
        </>
      )}
    </div>
  )
}

/**
 * Top-5-per-side player trend cards. Fetched lazily, only while this tab is
 * mounted (design D1 — no `venue` param, separate from `tendencias`). Each
 * side renders independently: a team can have fewer than 5 eligible players
 * since `<3` covered appearances excludes a player entirely (spec's
 * "Minimum sample and ranking" — never padded with ineligible players).
 */
export function PlayerTrendsTab({
  matchId,
  homeTeam,
  awayTeam,
}: {
  matchId: number
  homeTeam: TeamMini
  awayTeam: TeamMini
}) {
  const query = useMatchPlayerTrendsQuery(matchId)

  if (query.isLoading) {
    return <p className="text-sm text-text-secondary">Cargando tendencias de jugadores…</p>
  }
  if (query.isError) {
    return <p className="text-sm text-loss">No se pudieron cargar las tendencias de jugadores.</p>
  }
  if (!query.data) return null

  return (
    <div className="grid grid-cols-1 gap-8 lg:grid-cols-2">
      <TeamPlayerTrendsColumn team={homeTeam} players={query.data.home} />
      <TeamPlayerTrendsColumn team={awayTeam} players={query.data.away} />
    </div>
  )
}

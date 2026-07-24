import { useState } from 'react'
import type { PlayerStatsBySide } from './types'

interface PlayerStatsTableProps {
  playerStats: PlayerStatsBySide
  homeTeamName: string
  awayTeamName: string
}

function fmtDecimal(value: number | null): string {
  return value !== null ? value.toFixed(2) : '—'
}

export function PlayerStatsTable({ playerStats, homeTeamName, awayTeamName }: PlayerStatsTableProps) {
  const [side, setSide] = useState<'home' | 'away'>('home')

  if (playerStats.home.length === 0 && playerStats.away.length === 0) return null

  const players = side === 'home' ? playerStats.home : playerStats.away

  return (
    <div className="mb-10 rounded-card border border-border-subtle bg-panel p-8">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
          Estadísticas de jugadores
        </h2>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => setSide('home')}
            aria-pressed={side === 'home'}
            title={homeTeamName}
            className={`rounded-pill border px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.04em] ${
              side === 'home'
                ? 'border-accent bg-accent text-bg'
                : 'border-border-subtle text-text-secondary'
            }`}
          >
            Local
          </button>
          <button
            type="button"
            onClick={() => setSide('away')}
            aria-pressed={side === 'away'}
            title={awayTeamName}
            className={`rounded-pill border px-3 py-1.5 text-[11px] font-bold uppercase tracking-[0.04em] ${
              side === 'away'
                ? 'border-accent bg-accent text-bg'
                : 'border-border-subtle text-text-secondary'
            }`}
          >
            Visitante
          </button>
        </div>
      </div>

      {players.length === 0 ? (
        <p className="text-sm text-text-secondary">Sin datos de jugadores.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-[13px]">
            <thead>
              <tr className="border-b border-border-subtle text-[11px] uppercase tracking-[0.04em] text-text-muted">
                <th className="py-2 pr-2 font-semibold">Jugador</th>
                <th className="py-2 pr-2 text-right font-semibold">Min</th>
                <th className="py-2 pr-2 text-right font-semibold">Rating</th>
                <th className="py-2 pr-2 text-right font-semibold">Goles</th>
                <th className="py-2 pr-2 text-right font-semibold">Asist.</th>
                <th className="py-2 pr-2 text-right font-semibold">xG</th>
                <th className="py-2 pr-2 text-right font-semibold">xA</th>
                <th className="py-2 pr-2 text-right font-semibold">Tiros</th>
                <th className="py-2 pr-2 text-right font-semibold">Pases clave</th>
                <th className="py-2 text-right font-semibold">Entradas</th>
              </tr>
            </thead>
            <tbody>
              {players.map((player) => (
                <tr key={player.player_id} className="border-b border-border-subtle">
                  <td className="py-2 pr-2">
                    <span className="font-semibold">{player.name}</span>{' '}
                    <span className="text-text-muted">{player.position}</span>
                  </td>
                  <td className="py-2 pr-2 text-right">{player.minutes_played}</td>
                  <td className="py-2 pr-2 text-right">
                    {player.rating !== null ? player.rating.toFixed(1) : '—'}
                  </td>
                  <td className="py-2 pr-2 text-right">{player.goals}</td>
                  <td className="py-2 pr-2 text-right">{player.assists}</td>
                  <td className="py-2 pr-2 text-right">{fmtDecimal(player.xg)}</td>
                  <td className="py-2 pr-2 text-right">{fmtDecimal(player.xa)}</td>
                  <td className="py-2 pr-2 text-right">{player.shots}</td>
                  <td className="py-2 pr-2 text-right">{player.key_passes}</td>
                  <td className="py-2 text-right">{player.tackles}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

import { useState } from 'react'
import type { PlayerMatchStats, PlayerStatsBySide } from './types'
import { Tabs } from '../../components/Tabs'
import { tabButtonId, tabPanelId } from '../../components/tabIds'
import { CATEGORY_COLUMNS, CATEGORY_TABS, type CategoryId } from './playerStatColumns'

interface PlayerStatsTableProps {
  playerStats: PlayerStatsBySide
  homeTeamName: string
  awayTeamName: string
}

function CategoryTable({ players, category }: { players: PlayerMatchStats[]; category: CategoryId }) {
  const columns = CATEGORY_COLUMNS[category]
  const rows = category === 'portero' ? players.filter((player) => player.position === 'G') : players

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-[13px]">
        <thead>
          <tr className="border-b border-border-subtle text-[11px] uppercase tracking-[0.04em] text-text-muted">
            <th className="py-2 pr-2 font-semibold">Jugador</th>
            <th className="py-2 pr-2 text-right font-semibold">Min</th>
            <th className="py-2 pr-2 text-right font-semibold">Rating</th>
            {columns.map((column) => (
              <th key={column.key} className="py-2 pr-2 text-right font-semibold">
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((player) => (
            <tr key={player.player_id} className="border-b border-border-subtle">
              <td className="py-2 pr-2">
                <span className="text-text-muted">#{player.shirt_number ?? '—'}</span>{' '}
                <span className="font-semibold">{player.name}</span>{' '}
                <span className="text-text-muted">{player.position}</span>
              </td>
              <td className="py-2 pr-2 text-right">{player.minutes_played}</td>
              <td className="py-2 pr-2 text-right">
                {player.rating !== null ? player.rating.toFixed(1) : '—'}
              </td>
              {columns.map((column) => (
                <td key={column.key} className="py-2 pr-2 text-right">
                  {column.format ? column.format(player) : String(player[column.key])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function PlayerStatsTable({ playerStats, homeTeamName, awayTeamName }: PlayerStatsTableProps) {
  const [side, setSide] = useState<'home' | 'away'>('home')
  const [category, setCategory] = useState<CategoryId>('tiros')

  if (playerStats.home.length === 0 && playerStats.away.length === 0) return null

  const players = side === 'home' ? playerStats.home : playerStats.away
  const hasGK = players.some((player) => player.position === 'G')
  const visibleTabs = CATEGORY_TABS.filter((tab) => tab.id !== 'portero' || hasGK)
  const resolvedCategory: CategoryId = visibleTabs.some((tab) => tab.id === category) ? category : 'tiros'

  return (
    <div className="mb-6 rounded-card border border-border-subtle bg-panel px-6 py-5">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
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
        <>
          <div className="mb-4">
            <Tabs
              tabs={visibleTabs}
              activeId={resolvedCategory}
              onChange={(id) => setCategory(id as CategoryId)}
              size="sm"
              idPrefix="player-stats-category"
            />
          </div>
          <div
            role="tabpanel"
            id={tabPanelId('player-stats-category', resolvedCategory)}
            aria-labelledby={tabButtonId('player-stats-category', resolvedCategory)}
          >
            <CategoryTable players={players} category={resolvedCategory} />
          </div>
        </>
      )}
    </div>
  )
}

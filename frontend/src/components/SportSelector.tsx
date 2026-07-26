import { useState } from 'react'

interface Sport {
  id: string
  label: string
  available: boolean
}

/**
 * Hardcoded roster: only football has data today, MLB/NBA are shown as a
 * roadmap preview (disabled, "Próximamente"). Purely visual — selecting
 * football doesn't filter anything since there's nothing else to filter yet.
 * When a second sport gets real data, this needs an actual `sport` field
 * end-to-end (backend model/serializer + frontend types), which doesn't
 * exist anywhere in the codebase today.
 */
const SPORTS: Sport[] = [
  { id: 'football', label: 'Fútbol', available: true },
  { id: 'mlb', label: 'MLB', available: false },
  { id: 'nba', label: 'NBA', available: false },
]

export function SportSelector() {
  const [menuOpen, setMenuOpen] = useState(false)
  const [selectedSportId, setSelectedSportId] = useState(SPORTS[0].id)

  const selectedSport = SPORTS.find((sport) => sport.id === selectedSportId) ?? SPORTS[0]

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setMenuOpen((open) => !open)}
        className="flex items-center gap-2 rounded-pill border border-border-strong bg-panel px-3.5 py-2 text-sm font-semibold text-text-primary"
      >
        <span>{selectedSport.label}</span>
        <span className="text-xs text-text-muted">&#9662;</span>
      </button>

      {menuOpen && (
        <div className="absolute left-0 top-full z-10 mt-2 flex w-max flex-col gap-1 rounded-card border border-border-strong bg-panel p-2.5 shadow-xl">
          {SPORTS.map((sport) =>
            sport.available ? (
              <button
                key={sport.id}
                type="button"
                onClick={() => {
                  setSelectedSportId(sport.id)
                  setMenuOpen(false)
                }}
                className="whitespace-nowrap rounded px-3 py-2 text-left text-sm text-text-primary hover:bg-row-hover"
              >
                {sport.label}
              </button>
            ) : (
              <span
                key={sport.id}
                aria-disabled="true"
                className="flex cursor-not-allowed items-center justify-between gap-4 whitespace-nowrap rounded px-3 py-2 text-sm text-text-muted"
              >
                {sport.label}
                <span className="rounded-pill bg-bg px-2 py-0.5 text-[10px] font-bold uppercase tracking-[0.04em] text-text-muted">
                  Próximamente
                </span>
              </span>
            ),
          )}
        </div>
      )}
    </div>
  )
}

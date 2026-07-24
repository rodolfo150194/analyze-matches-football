import { createContext, useContext, useState } from 'react'
import type { ReactNode } from 'react'

interface SelectedLeagueContextValue {
  selectedLeagueId: number | null
  setSelectedLeagueId: (leagueId: number | null) => void
}

const SelectedLeagueContext = createContext<SelectedLeagueContextValue | undefined>(undefined)

export function SelectedLeagueProvider({ children }: { children: ReactNode }) {
  const [selectedLeagueId, setSelectedLeagueId] = useState<number | null>(null)

  return (
    <SelectedLeagueContext.Provider value={{ selectedLeagueId, setSelectedLeagueId }}>
      {children}
    </SelectedLeagueContext.Provider>
  )
}

export function useSelectedLeague(): SelectedLeagueContextValue {
  const context = useContext(SelectedLeagueContext)
  if (!context) {
    throw new Error('useSelectedLeague must be used within a SelectedLeagueProvider')
  }
  return context
}

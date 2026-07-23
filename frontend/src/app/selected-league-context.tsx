import { createContext, useContext, useEffect, useState } from 'react'
import type { ReactNode } from 'react'

const STORAGE_KEY = 'onside:selectedLeagueId'

interface SelectedLeagueContextValue {
  selectedLeagueId: number | null
  setSelectedLeagueId: (leagueId: number | null) => void
}

const SelectedLeagueContext = createContext<SelectedLeagueContextValue | undefined>(undefined)

function readInitialValue(): number | null {
  const stored = window.localStorage.getItem(STORAGE_KEY)
  if (stored === null) return null
  const parsed = Number(stored)
  return Number.isNaN(parsed) ? null : parsed
}

export function SelectedLeagueProvider({ children }: { children: ReactNode }) {
  const [selectedLeagueId, setSelectedLeagueId] = useState<number | null>(readInitialValue)

  useEffect(() => {
    if (selectedLeagueId === null) {
      window.localStorage.removeItem(STORAGE_KEY)
    } else {
      window.localStorage.setItem(STORAGE_KEY, String(selectedLeagueId))
    }
  }, [selectedLeagueId])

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

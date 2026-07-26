import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useTeamSearchQuery } from '../api/teams'
import { TeamCrest } from './TeamCrest'

const DEBOUNCE_MS = 300

export function SearchBox() {
  const navigate = useNavigate()
  const containerRef = useRef<HTMLDivElement>(null)
  const [term, setTerm] = useState('')
  const [debouncedTerm, setDebouncedTerm] = useState('')
  const [open, setOpen] = useState(false)

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedTerm(term), DEBOUNCE_MS)
    return () => clearTimeout(timer)
  }, [term])

  useEffect(() => {
    function handlePointerDown(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', handlePointerDown)
    return () => document.removeEventListener('mousedown', handlePointerDown)
  }, [])

  const searchQuery = useTeamSearchQuery(debouncedTerm)
  const results = searchQuery.data?.results ?? []
  const showDropdown = open && term.trim().length >= 2

  function selectTeam(teamId: number) {
    setTerm('')
    setDebouncedTerm('')
    setOpen(false)
    navigate(`/equipo/${teamId}`)
  }

  return (
    <div ref={containerRef} className="relative">
      <input
        type="text"
        role="combobox"
        aria-expanded={showDropdown}
        aria-controls="team-search-listbox"
        aria-autocomplete="list"
        placeholder="Buscar equipo..."
        value={term}
        onChange={(e) => {
          setTerm(e.target.value)
          setOpen(true)
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') setOpen(false)
        }}
        className="w-56 rounded-pill border border-border-strong bg-panel px-4 py-2.5 text-sm text-text-primary outline-none"
      />

      {showDropdown && (
        <div
          id="team-search-listbox"
          role="listbox"
          aria-label="Resultados de búsqueda de equipos"
          className="absolute left-0 top-full z-10 mt-2 w-72 rounded-card border border-border-strong bg-panel p-2 shadow-xl"
        >
          {searchQuery.isLoading && <p className="px-3 py-2 text-sm text-text-muted">Buscando…</p>}
          {searchQuery.isError && <p className="px-3 py-2 text-sm text-loss">No se pudo buscar equipos.</p>}
          {searchQuery.isSuccess && results.length === 0 && (
            <p className="px-3 py-2 text-sm text-text-muted">Sin resultados.</p>
          )}
          {results.map((team) => (
            <button
              key={team.id}
              type="button"
              role="option"
              aria-selected={false}
              onClick={() => selectTeam(team.id)}
              className="flex w-full items-center gap-2.5 rounded px-3 py-2 text-left text-sm text-text-primary hover:bg-row-hover"
            >
              <TeamCrest
                crestUrl={team.crest_url}
                name={team.name}
                className="h-6 w-6 shrink-0 bg-white text-[9px]"
                textColor="text-bg"
                decorative
              />
              <span className="truncate">{team.name}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

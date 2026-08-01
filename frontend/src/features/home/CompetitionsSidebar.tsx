import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { TeamCrest } from '../../components/TeamCrest'
import type { CompetitionCountryGroup } from './selectors'

/** Countries where every competition has zero matches on the selected day. */
function countriesWithoutMatches(
  countryGroups: CompetitionCountryGroup[],
  matchCounts: Map<number, number>,
): string[] {
  return countryGroups
    .filter((group) =>
      group.competitions.every((competition) => (matchCounts.get(competition.id) ?? 0) === 0),
    )
    .map((group) => group.country)
}

/**
 * League nav listing every competition, grouped País -> Ligas — independent
 * of the selected day, so it does not change when the `DateStrip` filter
 * changes (only the match list on the right does). Each league links to its
 * `/tabla/:id` page (standings + fixtures); the badge shows how many
 * matches that competition has on the selected day.
 *
 * Each country group can be collapsed to hide its league list; this is
 * purely a display toggle for this nav and has no effect on which matches
 * are shown (that's the job of a future country/league filter). Countries
 * with no match on the selected day are collapsed by default, keeping the
 * nav focused on groups that actually have games; the user can still
 * expand them manually.
 *
 *
 * Pinned flush to the viewport's left edge below the sticky app header —
 * `topOffset` is the header's measured height (see `useHeaderHeight` in
 * HomePage) rather than a guessed constant, since the header can wrap to a
 * taller two-row layout on narrower widths.
 */
export function CompetitionsSidebar({
  countryGroups,
  matchCounts,
  topOffset,
}: {
  countryGroups: CompetitionCountryGroup[]
  matchCounts: Map<number, number>
  topOffset: number
}) {
  const [collapsed, setCollapsed] = useState<Set<string>>(
    () => new Set(countriesWithoutMatches(countryGroups, matchCounts)),
  )

  // Re-collapse zero-match countries whenever the selected day changes
  // (matchCounts is a fresh Map per day in HomePage). Only ever adds — the
  // user's manual toggles for other countries are left untouched.
  useEffect(() => {
    setCollapsed((prev) => {
      const next = new Set(prev)
      for (const country of countriesWithoutMatches(countryGroups, matchCounts)) {
        next.add(country)
      }
      // The lazy initializer already covers the mount case; skip the no-op
      // setState so day changes only re-render when something actually changed.
      return next.size === prev.size ? prev : next
    })
  }, [countryGroups, matchCounts])

  const toggleCountry = (country: string) => {
    setCollapsed((prev) => {
      const next = new Set(prev)
      if (next.has(country)) {
        next.delete(country)
      } else {
        next.add(country)
      }
      return next
    })
  }

  return (
    <nav
      aria-label="Competiciones"
      className="scrollbar-theme fixed left-0 z-40 hidden w-64 flex-col gap-6 overflow-y-auto border-r border-border-subtle bg-panel px-5 py-6 lg:flex"
      style={{ top: topOffset, height: `calc(100vh - ${topOffset}px)` }}
    >
      {countryGroups.map((countryGroup) => {
        const isCollapsed = collapsed.has(countryGroup.country)
        return (
          <div key={countryGroup.country}>
            <button
              type="button"
              onClick={() => toggleCountry(countryGroup.country)}
              aria-expanded={!isCollapsed}
              className="mb-2 flex w-full items-center gap-2"
            >
              {countryGroup.countryFlag && (
                <img src={countryGroup.countryFlag} alt="" className="h-3 w-[18px] object-contain" />
              )}
              <span className="text-xs font-bold uppercase tracking-[0.06em] text-text-muted">
                {countryGroup.country}
              </span>
              <span
                className={`ml-auto text-text-muted transition-transform ${isCollapsed ? '-rotate-90' : ''}`}
              >
                &darr;
              </span>
            </button>
            {!isCollapsed && (
              <ul className="flex flex-col gap-0.5">
                {countryGroup.competitions.map((competition) => (
                  <li key={competition.id}>
                    <Link
                      to={`/tabla/${competition.id}`}
                      className="flex items-center justify-between gap-2 rounded px-2 py-1.5 text-sm text-text-secondary transition-colors hover:bg-row-hover hover:text-text-primary"
                    >
                      <span className="flex min-w-0 items-center gap-2">
                        <TeamCrest
                          crestUrl={competition.logo_url}
                          name={competition.name}
                          className="h-6 w-6 shrink-0 bg-white text-[9px]"
                          padding="p-0"
                          decorative
                        />
                        <span className="truncate">{competition.name}</span>
                      </span>
                      <span className="text-xs text-text-muted">{matchCounts.get(competition.id) ?? 0}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )
      })}
    </nav>
  )
}

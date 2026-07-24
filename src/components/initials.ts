/**
 * Circular-initials badge text (e.g. "Real Madrid" -> "RM"). Shared by Home
 * (featured match hero badges) and Equipo (team header badge) — extracted
 * here once a 2nd usage appeared, mirroring the same-pattern extraction
 * already done for `useLeaguesQuery`/`useStandingsQuery` into `src/api/`.
 */
export function getInitials(name: string): string {
  return name
    .split(' ')
    .filter(Boolean)
    .map((word) => word[0])
    .join('')
    .slice(0, 3)
    .toUpperCase()
}

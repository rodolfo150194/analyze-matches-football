import type { MatchListItem, StandingRow } from './types'

/**
 * There is no dedicated "live matches" endpoint (per spec). Featured-match
 * selection is a client-side heuristic, fed by two status-filtered queries
 * (`status=IN_PLAY`, `status=FINISHED` — see `useMatchesQuery`):
 *   1. Prefer an IN_PLAY match (first one found).
 *   2. Else the most recently played FINISHED match.
 *   3. Else null (no matches at all).
 *
 * Deliberately does NOT fall back to a "soonest SCHEDULED" match: the
 * `/matches/` endpoint only supports `-utc_date` (descending) ordering with
 * no ascending/"nearest future" option, so a single page of SCHEDULED
 * matches is dominated by the furthest-future fixtures (observed in the dev
 * DB: an unfiltered page 1 returned end-of-2027-season fixtures), making
 * "soonest" unreliable to compute without fetching every SCHEDULED page.
 * Not worth the complexity for a heuristic hero card — the empty-state
 * message covers the (currently: never, given 12k+ FINISHED matches in the
 * dev DB) case where a league has fixtures but no live/finished match yet.
 */
export function selectFeaturedMatch(matches: MatchListItem[]): MatchListItem | null {
  const inPlay = matches.filter((m) => m.status === 'IN_PLAY')
  if (inPlay.length > 0) return inPlay[0]

  const finished = matches.filter((m) => m.status === 'FINISHED')
  if (finished.length > 0) {
    return finished.reduce((latest, m) =>
      new Date(m.utc_date) > new Date(latest.utc_date) ? m : latest,
    )
  }

  return null
}

/** "Resultados en vivo" strip: remaining matches (featured excluded), capped. */
export function selectLiveMatches(
  matches: MatchListItem[],
  featuredMatchId: number | null,
  limit = 5,
): MatchListItem[] {
  return matches.filter((m) => m.id !== featuredMatchId).slice(0, limit)
}

/** Top standings panel: first N rows (already position-ordered by the API). */
export function topStandingsRows(rows: StandingRow[], limit = 4): StandingRow[] {
  return rows.slice(0, limit)
}

/**
 * Score header label, shared with Partido (Batch C4) — the 2nd real usage
 * of this exact "N – M, or 'vs' before kickoff" formatting, so it lives
 * here instead of being duplicated, mirroring the `getInitials` extraction
 * precedent from Batch C3.
 */
export function scoreLabel(match: MatchListItem): string {
  if (match.home_score === null || match.away_score === null) return 'vs'
  return `${match.home_score} – ${match.away_score}`
}

/**
 * Match-row status badge (text + Tailwind color class), shared with
 * Calendario (Batch C5) — the 2nd file using this exact status-to-label
 * mapping, so it moved here instead of being duplicated, mirroring the
 * `getInitials`/`scoreLabel` extraction precedent from Batches C3/C4.
 */
export function statusLabel(match: MatchListItem): { text: string; className: string } {
  switch (match.status) {
    case 'IN_PLAY':
      return { text: 'EN VIVO', className: 'text-accent' }
    case 'FINISHED':
      return { text: 'FINALIZADO', className: 'text-text-secondary' }
    case 'POSTPONED':
      return { text: 'APLAZADO', className: 'text-text-secondary' }
    case 'CANCELLED':
      return { text: 'CANCELADO', className: 'text-loss' }
    case 'SCHEDULED':
    default:
      return {
        text: new Date(match.utc_date).toLocaleTimeString('es-ES', {
          hour: '2-digit',
          minute: '2-digit',
        }),
        className: 'text-info',
      }
  }
}

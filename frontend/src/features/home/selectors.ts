import type { Competition } from '../../api/types'
import type { MatchListItem, MatchTrendsByMatch, TrendMarketKey } from './types'

export interface LeagueGroup {
  competition: Competition
  matches: MatchListItem[]
}

export interface CountryGroup {
  country: string
  countryFlag: string | null
  leagues: LeagueGroup[]
}

export interface CompetitionCountryGroup {
  country: string
  countryFlag: string | null
  competitions: Competition[]
}

/**
 * Manual importance ranking (lower = more prominent): UEFA club
 * competitions first in CL -> EL -> ECL order, then the "big 5" domestic
 * leagues. Everything else falls back to alphabetical, both for countries
 * (ranked by their most important competition) and for leagues within a
 * country.
 */
const COMPETITION_IMPORTANCE: Record<string, number> = {
  CL: 0,
  EL: 1,
  ECL: 2,
  PL: 10,
  PD: 11,
  BL1: 12,
  SA: 13,
  FL1: 14,
}

function competitionImportance(competition: Competition): number {
  return COMPETITION_IMPORTANCE[competition.code] ?? 100
}

/**
 * Groups ALL competitions País -> Ligas, independent of any day's matches —
 * used by `CompetitionsSidebar`, which lists every competition regardless of
 * the selected date (only the match list on the right changes with the day).
 */
export function groupCompetitionsByCountry(competitions: Competition[]): CompetitionCountryGroup[] {
  const countriesByName = new Map<string, CompetitionCountryGroup>()
  for (const competition of competitions) {
    let country = countriesByName.get(competition.country)
    if (!country) {
      country = { country: competition.country, countryFlag: competition.country_flag, competitions: [] }
      countriesByName.set(competition.country, country)
    }
    country.competitions.push(competition)
  }

  const countries = [...countriesByName.values()]
  for (const country of countries) {
    country.competitions.sort((a, b) => {
      const rankDiff = competitionImportance(a) - competitionImportance(b)
      return rankDiff !== 0 ? rankDiff : a.name.localeCompare(b.name)
    })
  }
  countries.sort((a, b) => {
    const rankDiff = competitionImportance(a.competitions[0]) - competitionImportance(b.competitions[0])
    return rankDiff !== 0 ? rankDiff : a.country.localeCompare(b.country)
  })

  return countries
}

/**
 * Groups today's matches País -> Liga -> Partidos for the home page.
 * Matches whose `competition_id` has no matching entry in `competitions`
 * are skipped (can't be placed under a country/league without one).
 * Countries sort alphabetically, leagues within a country by name, and
 * matches within a league by kickoff time ascending (soonest first) — the
 * reverse of `/matches/`'s own `-utc_date` ordering, which is display-order
 * for this jornada-style view rather than "most recent first".
 */
export function groupMatchesByCountryLeague(
  matches: MatchListItem[],
  competitions: Competition[],
): CountryGroup[] {
  const competitionById = new Map(competitions.map((c) => [c.id, c]))

  const leaguesById = new Map<number, LeagueGroup>()
  for (const match of matches) {
    const competition = competitionById.get(match.competition_id)
    if (!competition) continue

    let group = leaguesById.get(competition.id)
    if (!group) {
      group = { competition, matches: [] }
      leaguesById.set(competition.id, group)
    }
    group.matches.push(match)
  }

  for (const group of leaguesById.values()) {
    group.matches.sort((a, b) => new Date(a.utc_date).getTime() - new Date(b.utc_date).getTime())
  }

  const countriesByName = new Map<string, CountryGroup>()
  for (const group of leaguesById.values()) {
    const countryName = group.competition.country
    let country = countriesByName.get(countryName)
    if (!country) {
      country = { country: countryName, countryFlag: group.competition.country_flag, leagues: [] }
      countriesByName.set(countryName, country)
    }
    country.leagues.push(group)
  }

  const countries = [...countriesByName.values()]
  countries.sort((a, b) => a.country.localeCompare(b.country))
  for (const country of countries) {
    country.leagues.sort((a, b) => a.competition.name.localeCompare(b.competition.name))
  }

  return countries
}

/** Trend filter chip config, in display order — labels mirror the buul.app reference. */
export const TREND_MARKETS: { key: TrendMarketKey; label: string }[] = [
  { key: 'over_15', label: '+1.5 Goles' },
  { key: 'over_25', label: '+2.5 Goles' },
  { key: 'btts', label: 'Ambos anotan' },
  { key: 'corners', label: 'Corners' },
  { key: 'cards', label: 'Tarjetas' },
  { key: 'shots_on_target', label: 'Tiros a puerta' },
  { key: 'win_streak', label: 'Racha de victorias' },
  { key: 'lose_streak', label: 'Racha de derrotas' },
]

/**
 * Stricter than the backend's `TREND_THRESHOLD` (0.7, used for the filter
 * chips' "active" dot) — this is the bar for the standalone "tendencia
 * clara" badge on a match card, shown regardless of any selected filter.
 */
const STRONG_TREND_THRESHOLD = 0.8

/** Hit-rate markets only — win/lose streak's "rate" is a synthetic length proxy, not a real percentage, so it's excluded from the badge. */
const BADGE_MARKETS = TREND_MARKETS.filter(
  (market) => market.key !== 'win_streak' && market.key !== 'lose_streak',
)

export interface MatchTrendBadge {
  label: string
  rate: number
}

/**
 * The single strongest market (highest rate) where either team clears
 * `STRONG_TREND_THRESHOLD`, or `null` if none does / trends haven't loaded
 * yet for this match.
 */
export function matchStrongTrendBadge(
  match: MatchListItem,
  trendsByMatch: MatchTrendsByMatch,
): MatchTrendBadge | null {
  const matchTrends = trendsByMatch[match.id]
  if (!matchTrends) return null

  let best: MatchTrendBadge | null = null
  for (const { key, label } of BADGE_MARKETS) {
    const { home, away } = matchTrends[key]
    const rate = Math.max(home ?? 0, away ?? 0)
    if (rate >= STRONG_TREND_THRESHOLD && (best === null || rate > best.rate)) {
      best = { label, rate }
    }
  }
  return best
}

export interface MatchTrendIndicator {
  /** True if either team individually clears the trend threshold for this market. */
  active: boolean
  /** True if both teams clear it (amber dot) vs. just one (dark dot). */
  both: boolean
}

/**
 * `null` when the match has no trends data yet (still loading) or neither
 * team clears the threshold for `marketKey` — both cases mean "don't show
 * this match for this trend".
 */
export function matchTrendIndicator(
  match: MatchListItem,
  trendsByMatch: MatchTrendsByMatch,
  marketKey: TrendMarketKey,
): MatchTrendIndicator | null {
  const matchTrends = trendsByMatch[match.id]
  if (!matchTrends) return null

  const { home_active, away_active, both } = matchTrends[marketKey]
  if (!home_active && !away_active) return null

  return { active: true, both }
}

/**
 * Narrows `countryGroups` (already grouped by `groupMatchesByCountryLeague`)
 * down to matches where at least one team clears `marketKey`'s trend
 * threshold, dropping any league/country section left with no matches.
 * `marketKey === null` (no trend selected) returns `countryGroups` as-is.
 */
export function filterCountryGroupsByTrend(
  countryGroups: CountryGroup[],
  trendsByMatch: MatchTrendsByMatch,
  marketKey: TrendMarketKey | null,
): CountryGroup[] {
  if (marketKey === null) return countryGroups

  return countryGroups
    .map((countryGroup) => ({
      ...countryGroup,
      leagues: countryGroup.leagues
        .map((leagueGroup) => ({
          ...leagueGroup,
          matches: leagueGroup.matches.filter(
            (match) => matchTrendIndicator(match, trendsByMatch, marketKey) !== null,
          ),
        }))
        .filter((leagueGroup) => leagueGroup.matches.length > 0),
    }))
    .filter((countryGroup) => countryGroup.leagues.length > 0)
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

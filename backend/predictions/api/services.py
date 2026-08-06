"""Query helpers for the public read-only API (predictions/api/).

Team profile computed queries (`GET /api/teams/:id/`): xG trend over the
team's last FINISHED matches, next upcoming fixtures, recent form string,
and the team's latest `TeamStats` row. Kept out of serializers.py/views.py
so the computed queries stay thin and independently testable.
"""

from django.db.models import Q
from django.utils import timezone

from predictions.ml.stats import Z_80, wilson_interval
from predictions.ml.trend_confidence import resolve_trend_confidence
from predictions.models import Match, MatchPlayerStats, PlayerStats, Standing, TeamStats, TeamTrend
from predictions.views import calculate_standings


def team_xg_trend(team, limit=6):
    """Last `limit` FINISHED matches' xG for/against, from `team`'s perspective.

    Ordered most-recent-first. Returns fewer than `limit` items (never
    padded) when the team has played fewer FINISHED matches than `limit`.
    """
    matches = Match.objects.filter(
        Q(home_team=team) | Q(away_team=team),
        status='FINISHED',
    ).order_by('-utc_date', '-id')[:limit]

    trend = []
    for match in matches:
        is_home = match.home_team_id == team.id
        trend.append({
            'match_id': match.id,
            'utc_date': match.utc_date,
            'xg_for': match.xg_home if is_home else match.xg_away,
            'xg_against': match.xg_away if is_home else match.xg_home,
        })
    return trend


def upcoming_fixtures(team, limit=2):
    """Next `limit` SCHEDULED matches for `team`, soonest first.

    Returns `[]` (never an error) when the team has no upcoming matches.
    A currently live (IN_PLAY) match is not "upcoming" and is excluded.
    """
    return list(
        Match.objects.filter(
            Q(home_team=team) | Q(away_team=team),
            status='SCHEDULED',
        ).select_related(
            'competition', 'home_team', 'away_team',
        ).order_by('utc_date', 'id')[:limit]
    )


def _result_letter(match, team_id):
    """'W'/'D'/'L' for `team_id`'s result in `match`, or `None` if unplayed."""
    result = match.result
    if result is None:
        return None
    if result == 'D':
        return 'D'
    is_home = match.home_team_id == team_id
    return 'W' if (result == 'H') == is_home else 'L'


def recent_fixtures(team, limit=8):
    """Last `limit` FINISHED matches for `team`, most-recent-first, for the
    team profile's "últimos partidos" results list.

    Unlike `team_xg_trend` (xG-only) this carries the full scoreline and
    both team dicts, so the frontend can render result rows without a
    second request. `team_result` ('W'/'D'/'L') is derived by the
    serializer from the team's perspective via `_result_letter`.
    """
    return list(
        Match.objects.filter(
            Q(home_team=team) | Q(away_team=team),
            status='FINISHED',
        ).select_related(
            'competition', 'home_team', 'away_team',
        ).order_by('-utc_date', '-id')[:limit]
    )


def team_form(team, limit=5):
    """Recent form string, e.g. "WWDLW" (oldest -> most recent).

    Derived from the team's last `limit` FINISHED matches, from `team`'s
    own perspective, across ALL competitions -- distinct from the
    league-scoped `Standing.form` (populated by `run_standings`) surfaced
    in `_standing_context()`'s official branch.
    """
    matches = list(
        Match.objects.filter(
            Q(home_team=team) | Q(away_team=team),
            status='FINISHED',
        ).order_by('-utc_date', '-id')[:limit]
    )
    matches.reverse()  # oldest -> most recent, matching Standing.form convention

    letters = []
    for match in matches:
        letter = _result_letter(match, team.id)
        if letter is not None:
            letters.append(letter)
    return ''.join(letters)


def team_latest_team_stats(team):
    """Newest `TeamStats` row with played matches for `team`, or None.

    Single fallback source for both `current_team_stats` and
    `team_player_season_stats` when `team.competition` /
    `Competition.current_season` aren't configured (the API-Football sync
    never populates them) -- so the profile's stats block and its
    player-stats cards always agree on the same season + competition.
    Rows with `matches_played == 0` (season not started) are skipped, and
    ties prefer the row with more matches played (the domestic league
    over a cup, e.g. PL over CL).
    """
    return (
        TeamStats.objects.filter(team=team, matches_played__gt=0)
        .order_by('-season', '-matches_played', '-calculated_at')
        .first()
    )


def current_team_stats(team):
    """Latest `TeamStats` row for `team`'s current competition+season, or None.

    Falls back to `team_latest_team_stats` when the team has no competition
    or the competition has no `current_season` configured, so the team
    profile shows real stats instead of N/D. Mirrors Tabla's
    `current_season ?? seasons[0]` fallback.
    """
    competition = team.competition
    season = competition.current_season if competition else None
    if competition is not None and season is not None:
        return TeamStats.objects.filter(
            team=team, competition=competition, season=season,
        ).order_by('-calculated_at').first()

    return team_latest_team_stats(team)


def team_player_season_stats(team, season):
    """`PlayerStats` rows for `team`'s `season`, ordered by minutes played descending.

    Scoped to `team` + `team.competition_id` + `season` (design D5) when the
    team has a competition -- a player's row from a different team,
    competition, or season never appears, even for a player transferred
    mid-season. When `team.competition_id` is None (the API-Football sync
    never populates it), the competition of `team_latest_team_stats` is
    used instead so a team with rows in several competitions (e.g. PL + CL)
    doesn't double-count players in the frontend's season totals.
    """
    competition_id = team.competition_id
    if competition_id is None:
        latest = team_latest_team_stats(team)
        competition_id = latest.competition_id if latest is not None else None

    qs = PlayerStats.objects.filter(team=team, season=season)
    if competition_id is not None:
        qs = qs.filter(competition_id=competition_id)
    return qs.select_related('player').order_by('-minutes_played', 'player__name')


# --- Tendencias ("trends" filter, Home/Calendario) ----------------------
#
# A market "tendencia" is a team's hit-rate over its last TREND_WINDOW
# FINISHED matches (only counting matches where the underlying stat was
# synced — corners/cards/shots-on-target are only ~93% covered even for
# recent seasons, see project memory). Below TREND_MIN_SAMPLE covered
# matches the market is reported as `None` ("sin datos") rather than a
# possibly-noisy rate. Thresholds are absolute (not per-competition) on
# purpose: competitions genuinely differ (Bundesliga runs ~62% over-2.5,
# Serie A ~47%), and an absolute bar lets that difference show up honestly
# in how often each league's teams carry a trend, rather than washing it
# out with a per-league baseline.
TREND_WINDOW = 10
TREND_MIN_SAMPLE = 5
TREND_THRESHOLD = 0.7
STREAK_MIN_LENGTH = 3
# Matches fetched per team in one query, before filtering down to the last
# TREND_WINDOW that actually have each market's stat populated — comfortably
# above TREND_WINDOW so a run of stat-less matches doesn't starve the sample.
TREND_FETCH_POOL = 30

TREND_MARKETS = {
    'over_15': {
        'fields': (),
        'condition': lambda m: m.total_goals is not None and m.total_goals >= 2,
    },
    'over_25': {
        'fields': (),
        'condition': lambda m: m.total_goals is not None and m.total_goals >= 3,
    },
    'btts': {
        'fields': (),
        'condition': lambda m: bool(m.both_teams_scored),
    },
    'corners': {
        'fields': ('corners_home', 'corners_away'),
        'condition': lambda m: (m.corners_home + m.corners_away) >= 9,
    },
    'cards': {
        'fields': ('yellow_cards_home', 'yellow_cards_away'),
        'condition': lambda m: (
            m.yellow_cards_home + m.yellow_cards_away
            + (m.red_cards_home or 0) + (m.red_cards_away or 0)
        ) >= 4,
    },
    'shots_on_target': {
        'fields': ('shots_on_target_home', 'shots_on_target_away'),
        'condition': lambda m: (m.shots_on_target_home + m.shots_on_target_away) >= 8,
    },
}

TREND_MARKET_KEYS = list(TREND_MARKETS.keys()) + ['win_streak', 'lose_streak']


def _team_recent_pool(team_id, before_date, limit=TREND_FETCH_POOL, venue='all'):
    """`team_id`'s last `limit` FINISHED matches strictly before `before_date`, most-recent-first.

    `venue` restricts which side `team_id` played on ('home'/'away') before
    the `[:limit]` slice is applied, so e.g. "last 20 home matches" isn't
    starved by away matches occupying slots in an all-venue pool.
    """
    if venue == 'home':
        team_filter = Q(home_team_id=team_id)
    elif venue == 'away':
        team_filter = Q(away_team_id=team_id)
    else:
        team_filter = Q(home_team_id=team_id) | Q(away_team_id=team_id)

    return list(
        Match.objects.filter(
            team_filter,
            status='FINISHED',
            utc_date__lt=before_date,
        ).order_by('-utc_date', '-id')[:limit]
    )


def _market_rate(pool, market):
    """Hit-rate over the last TREND_WINDOW matches in `pool` that have `market`'s fields populated.

    Returns `(rate, hits, n)`; `rate`/`hits` are `None` when fewer than
    TREND_MIN_SAMPLE such matches exist (`n` still reports the covered count,
    the denominator a Wilson interval needs at serialization time -- see B).
    """
    covered = [m for m in pool if all(getattr(m, f) is not None for f in market['fields'])]
    covered = covered[:TREND_WINDOW]
    n = len(covered)
    if n < TREND_MIN_SAMPLE:
        return None, None, n
    hits = sum(1 for m in covered if market['condition'](m))
    return hits / n, hits, n


def _current_streak(pool, team_id):
    """(`'win'|'lose'|None`, length) of `team_id`'s current run, from `pool` (most-recent-first).

    Stops at the first draw, missing result, or a change in outcome. `None`
    type with length 0 when `pool` has fewer than STREAK_MIN_LENGTH matches
    to judge from at all.
    """
    if len(pool) < STREAK_MIN_LENGTH:
        return None, 0

    streak_type = None
    length = 0
    for match in pool:
        result = match.result
        if result is None or result == 'D':
            break
        is_home = match.home_team_id == team_id
        outcome = 'win' if (result == 'H') == is_home else 'lose'
        if streak_type is None:
            streak_type = outcome
        elif outcome != streak_type:
            break
        length += 1
    return streak_type, length


def _team_trends(team_id, before_date):
    """`{market_key: {'rate', 'hits', 'n', 'has_trend'}}` for every `TREND_MARKET_KEYS`.

    `hits`/`n` are the Wilson-interval inputs for proportion markets (B);
    streak markets carry `hits=None` since their `rate` is a synthetic
    length-based score, not a hit-rate over `n` trials -- see `_wilson_bounds`.
    """
    pool = _team_recent_pool(team_id, before_date)

    trends = {}
    for key, market in TREND_MARKETS.items():
        rate, hits, n = _market_rate(pool, market)
        trends[key] = {
            'rate': rate, 'hits': hits, 'n': n,
            'has_trend': rate is not None and rate >= TREND_THRESHOLD,
        }

    streak_type, length = _current_streak(pool, team_id)
    insufficient_sample = len(pool) < STREAK_MIN_LENGTH
    for key, kind in (('win_streak', 'win'), ('lose_streak', 'lose')):
        rate = None if insufficient_sample else (min(length / 5, 1.0) if streak_type == kind else 0.0)
        trends[key] = {
            'rate': rate, 'hits': None, 'n': None,
            'has_trend': streak_type == kind and length >= STREAK_MIN_LENGTH,
        }

    return trends


def get_or_compute_team_trends(team_id):
    """Read-through cache in front of `_team_trends(team_id, now)`.

    Returns the team's cached `TeamTrend.markets` snapshot, computing it and
    persisting the row on a cache miss. Only ever called for matches that
    haven't kicked off yet (see `compute_trends_for_matches`) — "current
    form" and "form as of that match's kickoff" are the same thing there, so
    a snapshot that's a bit behind (hasn't heard about a very recent result)
    is stale but never *wrong*, and self-heals on the next sync run's
    `refresh_team_trends` or the next cache miss.
    """
    cached = TeamTrend.objects.filter(team_id=team_id).first()
    if cached is not None:
        return cached.markets

    markets = _team_trends(team_id, timezone.now())
    TeamTrend.objects.update_or_create(team_id=team_id, defaults={'markets': markets})
    return markets


def refresh_team_trends(team_ids):
    """Recomputes and upserts `TeamTrend` for every id in `team_ids`.

    Called at the end of a sync command run so `/matches/trends/` reads for
    upcoming matches hit a warm cache instead of recomputing from scratch on
    every request — trends only change when a team's results change, which
    is exactly when this runs.
    """
    now = timezone.now()
    for team_id in team_ids:
        markets = _team_trends(team_id, now)
        TeamTrend.objects.update_or_create(team_id=team_id, defaults={'markets': markets})


def _wilson_bounds(entry):
    """`(lower, upper)` Wilson CI for a `_team_trends`-shaped `entry`, or `(None, None)`.

    Reads `hits`/`n` null-safely: pre-deploy cached `TeamTrend` rows lack
    those keys entirely (spec's "Pre-deploy cached TeamTrend row" scenario)
    and streak markets always carry `hits=None` (synthetic rate, not a
    proportion) — both degrade to `(None, None)` bounds, never an error.
    Uses the tier-3 default confidence (per-competition resolution is a
    later PR — see design D-7).
    """
    hits = entry.get('hits')
    n = entry.get('n')
    if hits is None or not n:
        return None, None
    return wilson_interval(hits, n, Z_80)


def _trend_market_entry(home_entry, away_entry):
    """One market's row for `compute_trends_for_matches`: home+away rate/CI/active state."""
    home_lower, home_upper = _wilson_bounds(home_entry)
    away_lower, away_upper = _wilson_bounds(away_entry)
    return {
        'home': home_entry['rate'],
        'away': away_entry['rate'],
        'home_active': home_entry['has_trend'],
        'away_active': away_entry['has_trend'],
        'both': home_entry['has_trend'] and away_entry['has_trend'],
        'home_lower': home_lower, 'home_upper': home_upper,
        'away_lower': away_lower, 'away_upper': away_upper,
    }


def compute_trends_for_matches(matches):
    """Per-match, per-market trend state for `matches` (a list/queryset of `Match`).

    `{match_id: {market_key: {'home', 'away', 'home_active', 'away_active',
    'both', 'home_lower', 'home_upper', 'away_lower', 'away_upper'}}}`.
    `home`/`away` are the team's hit-rate (0-1) over its form as of that
    match's own kickoff (`match.utc_date`), `None` when the team doesn't have
    enough covered matches to judge. `home_active`/`away_active` are whether
    that side individually clears `TREND_THRESHOLD`; `both` is their AND —
    it's the "both teams" vs. "just one team" split the trend filter/legend
    is built around. `*_lower`/`*_upper` are Wilson score interval bounds
    (B), `None` exactly when the matching rate is `None` (see `_wilson_bounds`).

    Cached per team_id, so a team appearing in more than one of `matches`
    only has its recent-form pool fetched once (using whichever match's
    kickoff is encountered first) — fine in practice since matches passed
    in here are always for the same day.

    Matches that already kicked off (`utc_date` in the past) always compute
    live against their own kickoff — full historical accuracy, unchanged
    from before. Matches still upcoming go through `get_or_compute_team_trends`
    (the `TeamTrend` cache) instead of recomputing per request, since "as of
    now" is the correct trend for any of them regardless of exact kickoff.
    """
    team_trends_cache = {}
    now = timezone.now()

    def get_team_trends(team_id, before_date):
        if team_id not in team_trends_cache:
            if before_date >= now:
                team_trends_cache[team_id] = get_or_compute_team_trends(team_id)
            else:
                team_trends_cache[team_id] = _team_trends(team_id, before_date)
        return team_trends_cache[team_id]

    output = {}
    for match in matches:
        home_trends = get_team_trends(match.home_team_id, match.utc_date)
        away_trends = get_team_trends(match.away_team_id, match.utc_date)
        output[match.id] = {
            key: _trend_market_entry(home_trends[key], away_trends[key])
            for key in TREND_MARKET_KEYS
        }
    return output


# --- Tendencias detail (`GET /api/matches/:id/tendencias/`) -------------
#
# Per-team match-history breakdown (results, goals, cards, corners, form,
# over/under distributions) over a team's last N FINISHED matches strictly
# before kickoff, independent from the "trends" hit-rate markets above.
TENDENCIAS_WINDOWS = (3, 5, 10, 20)
# Default window for the three tendencias-family endpoints. Kept as a named
# constant (not `TENDENCIAS_WINDOWS[1]`, whose index shifts when a new window
# is prepended) so the `last` default stays at 10.
TENDENCIAS_DEFAULT_WINDOW = 10
TENDENCIAS_VENUES = ('all', 'home', 'away')

# Additive `stat_markets` block (see design D2): table-driven over/under
# distributions for corners, shots, SOT and cards, at match-total and
# team (for-only) level. Lines are fixed constants, not per-competition
# (spec's Fixed Threshold Lines requirement). Cards counts yellow + red
# per side (design D3) via `'home'`/`'away'` (the yellow fields, deciding
# coverage) plus `'extra'` (red fields, coalesced with `or 0`).
STAT_MARKETS = {
    'corners': {
        'home': 'corners_home', 'away': 'corners_away',
        'total_lines': (8.5, 9.5, 10.5), 'team_lines': (3.5, 4.5, 5.5),
    },
    'shots': {
        'home': 'shots_home', 'away': 'shots_away',
        'total_lines': (20.5, 22.5, 24.5), 'team_lines': (9.5, 11.5, 13.5),
    },
    'shots_on_target': {
        'home': 'shots_on_target_home', 'away': 'shots_on_target_away',
        'total_lines': (6.5, 7.5, 8.5), 'team_lines': (2.5, 3.5, 4.5),
    },
    'cards': {
        'home': 'yellow_cards_home', 'away': 'yellow_cards_away',
        'extra': ('red_cards_home', 'red_cards_away'),
        'total_lines': (3.5, 4.5, 5.5), 'team_lines': (1.5, 2.5),
    },
}


def _goal_distribution(goals):
    """Over/under counts for a list of per-match goal counts (`over_X + under_X == len(goals)`)."""
    n = len(goals)
    return {
        'at_least_1': sum(1 for g in goals if g >= 1),
        'over_15': sum(1 for g in goals if g > 1.5),
        'under_15': n - sum(1 for g in goals if g > 1.5),
        'over_25': sum(1 for g in goals if g > 2.5),
        'under_25': n - sum(1 for g in goals if g > 2.5),
        'over_35': sum(1 for g in goals if g > 3.5),
        'under_35': n - sum(1 for g in goals if g > 3.5),
    }


def _match_total_distribution(pool):
    """Over/under counts on each match's combined `total_goals`, plus BTTS count, over `pool`."""
    totals = [m.total_goals for m in pool]
    n = len(totals)
    return {
        'over_15': sum(1 for t in totals if t > 1.5),
        'under_15': n - sum(1 for t in totals if t > 1.5),
        'over_25': sum(1 for t in totals if t > 2.5),
        'under_25': n - sum(1 for t in totals if t > 2.5),
        'over_35': sum(1 for t in totals if t > 3.5),
        'under_35': n - sum(1 for t in totals if t > 3.5),
        'btts': sum(1 for m in pool if m.both_teams_scored),
    }


def _line_distribution(values, lines):
    """`{'matches': n, 'over_XX': ..., 'under_XX': ...}` per `line` in `lines`, over `values`.

    `None` when `len(values)` (the covered-match count for this stat) is
    below `TREND_MIN_SAMPLE` -- each stat block gets this gate independently
    of the pool's overall `matches` (see design D5; unlike the ungated legacy
    `_goal_distribution`/`_match_total_distribution`, kept as-is for backward
    compat).
    """
    n = len(values)
    if n < TREND_MIN_SAMPLE:
        return None

    block = {'matches': n}
    for line in lines:
        key = str(line).replace('.', '')
        over = sum(1 for v in values if v > line)
        block[f'over_{key}'] = over
        block[f'under_{key}'] = n - over
    return block


def _covered_match_total_stat(pool, market):
    """Combined home+away totals for `market` over matches in `pool` where BOTH sides are covered.

    `market` is a `STAT_MARKETS` entry (`'home'`/`'away'` field names, plus
    optional `'extra'` field names -- e.g. red cards -- coalesced with `or 0`
    and added to the total without affecting coverage). A missing side is
    never coalesced to 0 for `'home'`/`'away'` themselves (see design D4) --
    that would fabricate a low total instead of reporting "no data".
    """
    extra_home, extra_away = market.get('extra', (None, None))
    totals = []
    for match in pool:
        home_value = getattr(match, market['home'])
        away_value = getattr(match, market['away'])
        if home_value is None or away_value is None:
            continue
        total = home_value + away_value
        if extra_home is not None:
            total += (getattr(match, extra_home) or 0) + (getattr(match, extra_away) or 0)
        totals.append(total)
    return totals


def _covered_team_stat(pool, team_id, home_field, away_field):
    """`{total, avg, matches}` for `team_id`'s `home_field`/`away_field` over covered matches in `pool`.

    `None` when no match in `pool` has the stat populated for `team_id`'s side.
    """
    values = []
    for match in pool:
        is_home = match.home_team_id == team_id
        value = getattr(match, home_field if is_home else away_field)
        if value is not None:
            values.append(value)

    if not values:
        return None

    total = sum(values)
    return {'total': total, 'avg': round(total / len(values), 2), 'matches': len(values)}


def _team_side_stat_values(pool, team_id, market):
    """`team_id`'s own (for-only) values for `market` over covered matches in `pool`.

    Mirrors `_covered_match_total_stat`'s coverage/`extra`-coalescing rules,
    but reads only `team_id`'s own side of `market['home']`/`market['away']`.
    """
    extra_home, extra_away = market.get('extra', (None, None))
    values = []
    for match in pool:
        is_home = match.home_team_id == team_id
        field = market['home'] if is_home else market['away']
        value = getattr(match, field)
        if value is None:
            continue
        if extra_home is not None:
            extra_field = extra_home if is_home else extra_away
            value += getattr(match, extra_field) or 0
        values.append(value)
    return values


def _stat_markets(pool, team_id):
    """Additive `stat_markets` block for `team_id` over `pool` (see design D1/D2).

    `{'match_totals': {stat: block|None}, 'team': {stat: block|None}}` for
    every `STAT_MARKETS` key -- `match_totals` on the combined home+away
    total, `team` on `team_id`'s own (for-only) values. Each block carries
    its own covered-match count and is `None` below `TREND_MIN_SAMPLE`,
    independent of the pool's overall `matches` (design D5).
    """
    match_totals = {}
    team = {}
    for stat_key, market in STAT_MARKETS.items():
        match_totals[stat_key] = _line_distribution(
            _covered_match_total_stat(pool, market), market['total_lines'],
        )
        team[stat_key] = _line_distribution(
            _team_side_stat_values(pool, team_id, market), market['team_lines'],
        )
    return {'match_totals': match_totals, 'team': team}


def _team_first_half(pool, team_id):
    """Additive `first_half` block for `team_id` over `pool`'s HT-covered subset.

    Only matches where BOTH `home_score_ht`/`away_score_ht` are populated
    count (mirrors `_covered_team_stat`'s coverage discipline -- HT scores
    aren't reliably synced for every match). Each sub-key is independently
    gated by `_line_distribution`'s min-sample rule.
    """
    scored = []
    conceded = []
    combined = []
    btts = 0
    for match in pool:
        if match.home_score_ht is None or match.away_score_ht is None:
            continue
        is_home = match.home_team_id == team_id
        scored.append(match.home_score_ht if is_home else match.away_score_ht)
        conceded.append(match.away_score_ht if is_home else match.home_score_ht)
        combined.append(match.home_score_ht + match.away_score_ht)
        if match.home_score_ht > 0 and match.away_score_ht > 0:
            btts += 1

    match_totals = _line_distribution(combined, (0.5, 1.5, 2.5))
    if match_totals is not None:
        match_totals['btts'] = btts

    return {
        'goals_scored_distribution': _line_distribution(scored, (0.5, 1.5)),
        'goals_conceded_distribution': _line_distribution(conceded, (0.5, 1.5)),
        'match_totals': match_totals,
    }


def _team_handicap(pool, team_id):
    """Additive `handicap` block: `team_id`'s own Asian Handicap cover-rate at -0.5/-1 over `pool`.

    Gated on `len(pool)` directly (not per-field via `_line_distribution`) --
    the final-score goal margin is derivable for every FINISHED match, unlike
    the nullable stat/HT fields the other blocks gate on. `-0.5` has no push;
    `-1` pushes when the margin is exactly 1.
    """
    n = len(pool)
    if n < TREND_MIN_SAMPLE:
        return None

    cover_05 = cover_1 = push_1 = 0
    for match in pool:
        is_home = match.home_team_id == team_id
        goals_for = match.home_score if is_home else match.away_score
        goals_against = match.away_score if is_home else match.home_score
        margin = goals_for - goals_against
        if margin >= 1:
            cover_05 += 1
        if margin >= 2:
            cover_1 += 1
        elif margin == 1:
            push_1 += 1

    return {
        'matches': n,
        'cover_05': cover_05,
        'lose_05': n - cover_05,
        'cover_1': cover_1,
        'push_1': push_1,
        'lose_1': n - cover_1 - push_1,
    }


def _ranks_for(competition, season):
    """`{team_id: position}` from `calculate_standings(competition, season)`, one query set for both sides."""
    return {row['team_id']: row['position'] for row in calculate_standings(competition, season)}


def _standing_context(competition, season, team_ids):
    """`{team_id: {...} | None}` standings context for each id in `team_ids`.

    Prefers the official `Standing` row (rank/points/goals_diff/description +
    season home/away split) for `competition`+`season`, one indexed query for
    every id at once. Falls back to `calculate_standings()`'s computed rank
    -- lazily, only if some id has no `Standing` row -- leaving the rest of
    the block `None` (no points/split data to compute a fallback for). A
    team with neither a `Standing` row nor any match in the season
    (scheduled or finished) maps to `None` entirely -- nothing to show. See design D5.
    """
    rows = {
        row.team_id: row
        for row in Standing.objects.filter(
            competition=competition, season=season, team_id__in=team_ids,
        )
    }

    fallback_ranks = None
    context = {}
    for team_id in team_ids:
        standing = rows.get(team_id)
        if standing is not None:
            context[team_id] = {
                'rank': standing.rank,
                'points': standing.points,
                'goals_diff': standing.goals_diff,
                'description': standing.description,
                'played': standing.played,
                'home': {
                    'played': standing.home_played,
                    'win': standing.home_win,
                    'draw': standing.home_draw,
                    'lose': standing.home_lose,
                    'goals_for': standing.home_goals_for,
                    'goals_against': standing.home_goals_against,
                },
                'away': {
                    'played': standing.away_played,
                    'win': standing.away_win,
                    'draw': standing.away_draw,
                    'lose': standing.away_lose,
                    'goals_for': standing.away_goals_for,
                    'goals_against': standing.away_goals_against,
                },
                'form': standing.form or None,
                'source': 'official',
            }
            continue

        if fallback_ranks is None:
            fallback_ranks = _ranks_for(competition, season)
        rank = fallback_ranks.get(team_id)
        context[team_id] = None if rank is None else {
            'rank': rank, 'points': None, 'goals_diff': None,
            'description': None, 'played': None, 'home': None, 'away': None,
            'form': None,
            'source': 'computed',
        }

    return context


def _team_tendencias(team_id, before_date, last, venue, standing):
    """Tendencias block for `team_id` over its last `last` FINISHED matches (filtered by `venue`).

    `standing` is this team's `_standing_context(...)` entry (`dict | None`);
    its `rank` (or `None`) also becomes the block's top-level `rank`.
    """
    pool = _team_recent_pool(team_id, before_date, limit=last, venue=venue)
    matches = len(pool)

    wins = draws = losses = 0
    clean_sheets = failed_to_score = 0
    goals_for_total = goals_against_total = 0
    scored = []
    conceded = []

    for match in pool:
        is_home = match.home_team_id == team_id
        goals_for = match.home_score if is_home else match.away_score
        goals_against = match.away_score if is_home else match.home_score
        goals_for_total += goals_for
        goals_against_total += goals_against
        scored.append(goals_for)
        conceded.append(goals_against)
        if goals_against == 0:
            clean_sheets += 1
        if goals_for == 0:
            failed_to_score += 1

        letter = _result_letter(match, team_id)
        if letter == 'W':
            wins += 1
        elif letter == 'D':
            draws += 1
        elif letter == 'L':
            losses += 1

    form = [_result_letter(match, team_id) for match in pool[:5]][::-1]

    return {
        'team_id': team_id,
        'rank': standing['rank'] if standing else None,
        'matches': matches,
        'wins': wins,
        'draws': draws,
        'losses': losses,
        'goals_for': {
            'total': goals_for_total,
            'avg': round(goals_for_total / matches, 2) if matches else None,
        },
        'goals_against': {
            'total': goals_against_total,
            'avg': round(goals_against_total / matches, 2) if matches else None,
        },
        'clean_sheets': clean_sheets,
        'failed_to_score': failed_to_score,
        'yellow_cards': _covered_team_stat(pool, team_id, 'yellow_cards_home', 'yellow_cards_away'),
        'corners': _covered_team_stat(pool, team_id, 'corners_home', 'corners_away'),
        'shots': _covered_team_stat(pool, team_id, 'shots_home', 'shots_away'),
        'shots_on_target': _covered_team_stat(pool, team_id, 'shots_on_target_home', 'shots_on_target_away'),
        'fouls': _covered_team_stat(pool, team_id, 'fouls_home', 'fouls_away'),
        'offsides': _covered_team_stat(pool, team_id, 'offsides_home', 'offsides_away'),
        'possession': _covered_team_stat(pool, team_id, 'possession_home', 'possession_away'),
        'xg': _covered_team_stat(pool, team_id, 'xg_home', 'xg_away'),
        'standing': standing,
        'form': form,
        'goals_scored_distribution': _goal_distribution(scored),
        'goals_conceded_distribution': _goal_distribution(conceded),
        'match_totals': _match_total_distribution(pool),
        'stat_markets': _stat_markets(pool, team_id),
        'first_half': _team_first_half(pool, team_id),
        'handicap': _team_handicap(pool, team_id),
    }


# Additive `config` block (C): exposes the trend/CI constants the frontend
# otherwise had hardcoded (`GoalsBreakdown.tsx`'s `0.7` threshold, no CI at
# all). `trend_threshold`/`trend_min_sample`/`trend_window` are static;
# `confidence`/`z`/`confidence_scope` (G) are resolved per match below via
# `resolve_trend_confidence`, falling back to this dict's tier-3 default.
TREND_CONFIG = {
    'trend_threshold': TREND_THRESHOLD,
    'trend_min_sample': TREND_MIN_SAMPLE,
    'trend_window': TREND_WINDOW,
}


def match_tendencias(match, last=10, venue='all'):
    """Home/away tendencias payload for `match`, over each team's last `last` FINISHED matches."""
    team_ids = [match.home_team_id, match.away_team_id]
    standings = _standing_context(match.competition, match.season, team_ids)
    confidence, z, confidence_scope = resolve_trend_confidence(match.competition, match.season)
    return {
        'last': last,
        'venue': venue,
        'config': {
            **TREND_CONFIG,
            'confidence': confidence,
            'z': z,
            'confidence_scope': confidence_scope,
        },
        'home': _team_tendencias(match.home_team_id, match.utc_date, last, venue, standings[match.home_team_id]),
        'away': _team_tendencias(match.away_team_id, match.utc_date, last, venue, standings[match.away_team_id]),
    }


# --- Player trends (`GET /api/matches/:id/player-trends/`) --------------
#
# Top-5-per-side player trend ranking over each team's last
# PLAYER_TREND_WINDOW FINISHED matches. No lineup exists pre-kickoff, so the
# candidate pool is every player with a MatchPlayerStats row in that team's
# recent matches (not the eventual starting XI). Kept as its own lazy action
# rather than folded into `tendencias` -- see design D1 -- since it doesn't
# vary by `venue` and is the heaviest query in the tendencias family.
PLAYER_TREND_WINDOW = 10
PLAYER_TREND_MIN_APPEARANCES = 3
PLAYER_TREND_TOP_N = 5

# (stat_field, threshold_line) per market. Sanity-checked against the real
# `MatchPlayerStats` distribution (~43.5k covered rows, `minutes_played__gt=0`,
# 2026-07-27): goals (9.2% nonzero), assists (6.9%), xg (mean 0.163, p75
# 0.19, p90 0.46 -> line 0.3 sits ~p80), xa (mean 0.067, p90 0.20 -> line 0.2
# sits ~p90), rating (p50 6.80, p75 7.20 -> line 7.0 sits ~p60), yellow_card
# (13.4% base rate) -- all produce a non-degenerate spread.
#
# `shots`/`shots_on_target`/`key_passes`/`tackles` are near-unpopulated in
# the current dataset (<0.2% of covered rows are nonzero, across every
# competition and date range checked) -- a pre-existing sync gap upstream
# (these per-player fields aren't reliably filled by the current
# API-Football/Sofascore sync, unlike the team-level `Match.shots_home/away`
# used in `_team_tendencias`), not something this endpoint can fix by
# picking a different line. Kept at the values a real threshold would use
# once that data lands. These four are non-nullable, so a per-row sync gap
# can't be told apart from a genuine zero -- see `NON_NULLABLE_SYNC_GAP_FIELDS`
# for how coverage is decided pool-wide instead, reporting the market as
# uncovered (`appearances: 0`) rather than a fabricated 0.0 avg / 0% rate.
PLAYER_TREND_MARKETS = {
    'goals': ('goals', 1),
    'assists': ('assists', 1),
    'shots': ('shots', 2),
    'shots_on_target': ('shots_on_target', 1),
    'key_passes': ('key_passes', 2),
    'tackles': ('tackles', 3),
    'yellow_card': ('yellow_card', True),
    'xg': ('xg', 0.3),
    'xa': ('xa', 0.2),
    'rating': ('rating', 7.0),
}
PLAYER_TREND_STAT_FIELDS = tuple(field for field, _line in PLAYER_TREND_MARKETS.values())

# `shots`/`shots_on_target`/`key_passes`/`tackles` are non-nullable
# `IntegerField(default=0)` -- a sync gap (stat never reported for this
# competition/period) is indistinguishable from a genuine 0 at the row
# level, unlike `rating`/`xg`/`xa` (nullable `FloatField`). Coverage for
# these four is therefore decided pool-wide in `_team_player_trends`, not
# per-row -- see `_player_market_stats`'s `tracked` param.
NON_NULLABLE_SYNC_GAP_FIELDS = frozenset({'shots', 'shots_on_target', 'key_passes', 'tackles'})


def _player_market_stats(rows, field, line, tracked=True):
    """`{rate, avg, line, appearances}` for one market over a player's covered `rows`.

    `appearances` here is per-market (rows where `field` isn't `None`), which
    can be lower than the player's total covered appearances for the
    nullable fields (`rating`/`xg`/`xa`) -- `rate`/`avg` are `None` rather
    than a fabricated 0 when a market has no covered rows at all.

    `tracked=False` forces that same "no coverage" result even though
    `field` is never `None` at the row level -- used for the four
    `NON_NULLABLE_SYNC_GAP_FIELDS` markets when nothing in the team's whole
    recent-match pool ever reports a nonzero value for `field` (see
    `_team_player_trends`): that pattern means the stat isn't tracked for
    this context at all, not that every player genuinely recorded a zero.
    """
    if not tracked:
        return {'rate': None, 'avg': None, 'line': line, 'appearances': 0}

    values = [row[field] for row in rows if row[field] is not None]
    appearances = len(values)
    if appearances == 0:
        return {'rate': None, 'avg': None, 'line': line, 'appearances': 0}

    if line is True:
        hits = sum(1 for v in values if v)
        avg = round(hits / appearances, 2)
    else:
        hits = sum(1 for v in values if v >= line)
        avg = round(sum(values) / appearances, 2)

    return {'rate': round(hits / appearances, 2), 'avg': avg, 'line': line, 'appearances': appearances}


def _team_player_trends(team_id, before_date, last):
    """Top `PLAYER_TREND_TOP_N` ranked players for `team_id`, over its last `last` FINISHED matches.

    Two queries total (see design D3): the recent-match pool, then one flat
    `MatchPlayerStats` fetch for every candidate across that pool, folded
    per player in Python -- constant cost regardless of squad size.
    """
    pool = _team_recent_pool(team_id, before_date, limit=last)
    if not pool:
        return []
    match_ids = [match.id for match in pool]

    rows = list(MatchPlayerStats.objects.filter(
        match_id__in=match_ids, team_id=team_id, minutes_played__gt=0,
    ).values('player_id', 'player__name', 'player__position', 'player__photo', *PLAYER_TREND_STAT_FIELDS))

    # Pool-wide (whole team, whole window), not per-player -- see
    # `NON_NULLABLE_SYNC_GAP_FIELDS`/`_player_market_stats`.
    tracked_fields = {
        field: any(row[field] for row in rows) for field in NON_NULLABLE_SYNC_GAP_FIELDS
    }

    by_player = {}
    for row in rows:
        by_player.setdefault(row['player_id'], []).append(row)

    players = []
    for player_id, player_rows in by_player.items():
        appearances = len(player_rows)
        if appearances < PLAYER_TREND_MIN_APPEARANCES:
            continue

        markets = {
            key: _player_market_stats(
                player_rows, field, line, tracked=tracked_fields.get(field, True),
            )
            for key, (field, line) in PLAYER_TREND_MARKETS.items()
        }
        # Ties -> more (per-market) appearances -> declared PLAYER_TREND_MARKETS
        # order (max() keeps the first-seen item on a tie -- see design D6).
        headline = max(
            PLAYER_TREND_MARKETS,
            key=lambda key: (
                markets[key]['rate'] if markets[key]['rate'] is not None else -1,
                markets[key]['appearances'],
            ),
        )
        sample = player_rows[0]
        players.append({
            'player_id': player_id,
            'name': sample['player__name'],
            'position': sample['player__position'],
            'photo': sample['player__photo'],
            'appearances': appearances,
            'headline': headline,
            'markets': markets,
        })

    players.sort(
        key=lambda p: (
            p['markets'][p['headline']]['rate'] or 0,
            p['appearances'],
            p['markets'][p['headline']]['avg'] or 0,
        ),
        reverse=True,
    )
    return players[:PLAYER_TREND_TOP_N]


def match_player_trends(match, last=PLAYER_TREND_WINDOW):
    """Top-5-per-side player trend rankings for `match`, over each team's last `last` FINISHED matches."""
    return {
        'last': last,
        'home': _team_player_trends(match.home_team_id, match.utc_date, last),
        'away': _team_player_trends(match.away_team_id, match.utc_date, last),
    }


# --- Insights (`GET /api/matches/:id/insights/`) -------------------------
#
# Cross-scope "best combined market" per category: for each of result/goals/
# corners/shots/shots_on_target/cards, checks whether H2H history, the home
# team's own recent form, and the away team's own recent form independently
# agree on the same market+line clearing TREND_MIN_SAMPLE/TREND_THRESHOLD --
# the more scopes agree, the higher the confidence. Backend returns
# structured numbers only; copy/formatting lives in the frontend.


def _h2h_pool(team_a_id, team_b_id, before_date, limit=TREND_FETCH_POOL):
    """Last `limit` FINISHED head-to-head matches between the two teams, strictly before `before_date`, most-recent-first."""
    return list(
        Match.objects.filter(
            Q(home_team_id=team_a_id, away_team_id=team_b_id)
            | Q(home_team_id=team_b_id, away_team_id=team_a_id),
            status='FINISHED',
            utc_date__lt=before_date,
        ).order_by('-utc_date', '-id')[:limit]
    )


# `result`/`goals` are special-cased (no fixed line table); corners/shots/
# shots_on_target/cards reuse their exact `STAT_MARKETS` entry so the field
# names/lines are never duplicated.
INSIGHT_CATEGORIES = {
    'result': None,
    'goals': None,
    'corners': STAT_MARKETS['corners'],
    'shots': STAT_MARKETS['shots'],
    'shots_on_target': STAT_MARKETS['shots_on_target'],
    'cards': STAT_MARKETS['cards'],
}

def _result_candidates(letters, is_home):
    """1/X/2 (+1X/X2 double-chance) candidates from `letters` ('W'/'D'/'L').

    `is_home` anchors polarity at the source: a home-side win -> '1', an
    away-side win -> '2' -- correct for every scope, since h2h/home
    reference the home team and the away scope references the away team.
    """
    n = len(letters)
    wins = sum(1 for letter in letters if letter == 'W')
    draws = sum(1 for letter in letters if letter == 'D')
    losses = sum(1 for letter in letters if letter == 'L')
    win_market, loss_market = ('1', '2') if is_home else ('2', '1')
    double_win, double_loss = ('1X', 'X2') if is_home else ('X2', '1X')

    def candidate(market, hits):
        return {'market': market, 'line': None, 'hits': hits, 'sample': n, 'rate': (hits / n) if n else 0.0}

    return [
        candidate(win_market, wins),
        candidate('X', draws),
        candidate(loss_market, losses),
        candidate(double_win, wins + draws),
        candidate(double_loss, draws + losses),
    ]


def _over_under_pair(line, hits_over, n):
    """`[over_candidate, under_candidate]` at `line`, given the over hit count and sample size `n`."""
    def candidate(market, hits):
        return {'market': market, 'line': line, 'hits': hits, 'sample': n, 'rate': (hits / n) if n else 0.0}
    return [candidate('over', hits_over), candidate('under', n - hits_over)]


def _goals_candidates(dist, n):
    """Over/under candidates at 1.5/2.5/3.5, from a `_match_total_distribution` result."""
    candidates = []
    for line, suffix in ((1.5, '15'), (2.5, '25'), (3.5, '35')):
        candidates += _over_under_pair(line, dist[f'over_{suffix}'], n)
    return candidates


def _stat_candidates(values, lines):
    """Over/under candidates at each `line`, over already-covered-filtered `values`."""
    n = len(values)
    candidates = []
    for line in lines:
        candidates += _over_under_pair(line, sum(1 for v in values if v > line), n)
    return candidates


def _category_scope(pool, category_key, team_id, is_home):
    """`(candidates, block)` for one scope of `category_key`, computing the underlying stat once.

    `candidates` feeds `_category_strategy`'s cross-scope agreement check;
    `block` is the raw display data for the same scope. `is_home` anchors
    the `result` category's 1/X/2 polarity to `team_id`'s actual side in the
    fixture (see `_result_candidates`). Other categories use match-TOTAL
    distributions only -- team-level for-only splits stay exclusive to
    Tendencias.
    """
    if category_key == 'result':
        letters = [letter for letter in (_result_letter(m, team_id) for m in pool) if letter is not None]
        block = {
            'wins': sum(1 for letter in letters if letter == 'W'),
            'draws': sum(1 for letter in letters if letter == 'D'),
            'losses': sum(1 for letter in letters if letter == 'L'),
            'matches': len(pool),
        }
        return _result_candidates(letters, is_home), block
    if category_key == 'goals':
        dist = _match_total_distribution(pool)
        return _goals_candidates(dist, len(pool)), {**dist, 'matches': len(pool)}
    market = INSIGHT_CATEGORIES[category_key]
    values = _covered_match_total_stat(pool, market)
    return _stat_candidates(values, market['total_lines']), _line_distribution(values, market['total_lines'])


def _category_strategy(h2h_candidates, home_candidates, away_candidates):
    """Best-agreeing `(market, line)` combo across the 3 scopes, or `None` if nothing clears the gate.

    Candidates (each scope's `_category_scope(...)` candidates list) are
    grouped by `(market, line)`; the combo with the most scopes clearing
    `TREND_MIN_SAMPLE`/`TREND_THRESHOLD` wins (ties -> highest average rate,
    then highest total sample across the agreeing scopes; a further tie
    keeps the first-seen combo, matching `_team_player_trends`' `max()`
    tie-break convention).
    """
    named_scopes = (('h2h', h2h_candidates), ('home', home_candidates), ('away', away_candidates))

    by_key = {}  # (market, line) -> {scope_name: candidate}
    for scope_name, candidates in named_scopes:
        for candidate in candidates:
            key = (candidate['market'], candidate['line'])
            by_key.setdefault(key, {})[scope_name] = candidate

    def clears_gate(candidate):
        return candidate['sample'] >= TREND_MIN_SAMPLE and candidate['rate'] >= TREND_THRESHOLD

    best = None  # (key, scope_candidates, agreeing_scopes, avg_rate, total_sample)
    for key, scope_candidates in by_key.items():
        agreeing = [name for name, c in scope_candidates.items() if clears_gate(c)]
        if not agreeing:
            continue
        avg_rate = sum(scope_candidates[name]['rate'] for name in agreeing) / len(agreeing)
        total_sample = sum(scope_candidates[name]['sample'] for name in agreeing)
        candidate_tuple = (key, scope_candidates, agreeing, avg_rate, total_sample)
        if best is None or (len(agreeing), avg_rate, total_sample) > (len(best[2]), best[3], best[4]):
            best = candidate_tuple

    if best is None:
        return None

    (market, line), scope_candidates, agreeing, _avg_rate, _total_sample = best
    confidence = {3: 'high', 2: 'medium', 1: 'low'}[len(agreeing)]

    return {
        'market': market,
        'line': line,
        'confidence': confidence,
        'agreeing_scopes': agreeing,
        'scopes': {
            name: {'rate': c['rate'], 'sample': c['sample']}
            for name, c in scope_candidates.items()
        },
    }


def match_insights(match, last=10):
    """Cross-scope 'best combined market' per category for `match` (see `_category_strategy`)."""
    pool = _h2h_pool(match.home_team_id, match.away_team_id, match.utc_date, limit=last)
    home_pool = _team_recent_pool(match.home_team_id, match.utc_date, limit=last)
    away_pool = _team_recent_pool(match.away_team_id, match.utc_date, limit=last)

    categories = []
    for key in INSIGHT_CATEGORIES:
        h2h_candidates, h2h_block = _category_scope(pool, key, match.home_team_id, is_home=True)
        home_candidates, home_block = _category_scope(home_pool, key, match.home_team_id, is_home=True)
        away_candidates, away_block = _category_scope(away_pool, key, match.away_team_id, is_home=False)

        categories.append({
            'key': key,
            'scopes': {'h2h': h2h_block, 'home': home_block, 'away': away_block},
            'strategy': _category_strategy(h2h_candidates, home_candidates, away_candidates),
        })

    return {'last': last, 'h2h_matches': len(pool), 'categories': categories}


# --- Fixture context (`MatchDetailSerializer.fixture_context`, SCHEDULED-only) ---
#
# H2H-adjacent panel: for each side, the immediate previous FINISHED match
# and immediate next SCHEDULED match (not a wider recent-form window -- see
# spec's stated assumption), plus a rotation-risk/stakes read on those
# adjacent fixtures. Lives on the match detail serializer rather than its
# own endpoint (design D2) -- only meaningful pre-kickoff, gated on
# `status == 'SCHEDULED'` there, mirroring the existing `get_odds` branch.

# API-Football's `Standing.description` free text isn't a controlled
# vocabulary, but every value observed in this codebase's fixtures/sync
# follows the same "Relegation" / "...Champions League..." substrings API-
# Football itself uses -- matched case-insensitively rather than as an
# exhaustive enum. `rank` alone can't say "relegation" (table size varies
# per competition), so this only ever reads `description`; no description
# means no signal, never a guess from `rank`.
_TITLE_ZONE_KEYWORDS = ('champions league', 'title')
_RELEGATION_ZONE_KEYWORDS = ('relegation',)


def _standing_stakes(standing_entry):
    """`'title' | 'relegation' | None`, keyword-derived from a `_standing_context` entry's `description`.

    `None` whenever there's no `description` to read (no `Standing` row at
    all, or only the rank-only `calculate_standings()` fallback) -- never
    fabricated from `rank` alone. See spec's "No Standing data" scenario.
    """
    if standing_entry is None or not standing_entry.get('description'):
        return None
    description = standing_entry['description'].lower()
    if any(keyword in description for keyword in _RELEGATION_ZONE_KEYWORDS):
        return 'relegation'
    if any(keyword in description for keyword in _TITLE_ZONE_KEYWORDS):
        return 'title'
    return None


def _adjacent_fixtures(team_id, match):
    """`{'previous': Match|None, 'next': Match|None}` immediately around `match` for `team_id`.

    `previous` is the last FINISHED match strictly before `match.utc_date`;
    `next` is the next SCHEDULED match strictly after it, excluding `match`
    itself (it would otherwise match its own SCHEDULED status/date, since
    `match` is one of this team's own upcoming fixtures).
    """
    team_filter = Q(home_team_id=team_id) | Q(away_team_id=team_id)

    previous = Match.objects.filter(
        team_filter, status='FINISHED', utc_date__lt=match.utc_date,
    ).select_related('competition', 'home_team', 'away_team').order_by('-utc_date', '-id').first()

    next_match = Match.objects.filter(
        team_filter, status='SCHEDULED', utc_date__gt=match.utc_date,
    ).exclude(pk=match.pk).select_related(
        'competition', 'home_team', 'away_team',
    ).order_by('utc_date', 'id').first()

    return {'previous': previous, 'next': next_match}


def _adjacent_match_entry(current_match, team_id, adjacent_match, standings_by_team):
    """One `previous`/`next` entry of `_fixture_context`, or `None` when `adjacent_match` is `None`."""
    if adjacent_match is None:
        return None

    is_home = adjacent_match.home_team_id == team_id
    opponent = adjacent_match.away_team if is_home else adjacent_match.home_team
    standing_entry = standings_by_team.get(opponent.id)

    return {
        'match_id': adjacent_match.id,
        'utc_date': adjacent_match.utc_date,
        'opponent': {'id': opponent.id, 'name': opponent.name},
        'competition': {
            'id': adjacent_match.competition_id,
            'name': adjacent_match.competition.name,
            'code': adjacent_match.competition.code,
            'league_type': adjacent_match.competition.league_type,
        },
        'different_competition': adjacent_match.competition_id != current_match.competition_id,
        'different_league_type': bool(
            adjacent_match.competition.league_type
            and current_match.competition.league_type
            and adjacent_match.competition.league_type != current_match.competition.league_type
        ),
        'opponent_standing': None if standing_entry is None else {
            'rank': standing_entry['rank'],
            'description': standing_entry['description'],
        },
        'opponent_stakes': _standing_stakes(standing_entry),
    }


def _fixture_context(match):
    """`{'home': {...}, 'away': {...}}` fixture-context panel for `match` (see design D2).

    4 queries for the adjacent matches themselves (previous + next, per
    side), plus one `_standing_context` call per distinct
    (competition, season) group among the adjacent opponents found -- most
    commonly 1, since a team's immediate neighboring fixtures are usually in
    the same competition as the one being viewed.
    """
    home_adjacent = _adjacent_fixtures(match.home_team_id, match)
    away_adjacent = _adjacent_fixtures(match.away_team_id, match)

    groups = {}  # (competition_id, season) -> {'competition': Competition, 'team_ids': set}
    for team_id, adjacent in (
        (match.home_team_id, home_adjacent), (match.away_team_id, away_adjacent),
    ):
        for slot in ('previous', 'next'):
            adjacent_match = adjacent[slot]
            if adjacent_match is None:
                continue
            is_home = adjacent_match.home_team_id == team_id
            opponent_id = adjacent_match.away_team_id if is_home else adjacent_match.home_team_id
            key = (adjacent_match.competition_id, adjacent_match.season)
            group = groups.setdefault(key, {'competition': adjacent_match.competition, 'team_ids': set()})
            group['team_ids'].add(opponent_id)

    standings_by_team = {}
    for (competition_id, season), group in groups.items():
        standings_by_team.update(_standing_context(group['competition'], season, list(group['team_ids'])))

    def side_context(team_id, adjacent):
        previous, next_match = adjacent['previous'], adjacent['next']
        return {
            'rest_days_since_prev': (
                None if previous is None else (match.utc_date - previous.utc_date).days
            ),
            'days_until_next': (
                None if next_match is None else (next_match.utc_date - match.utc_date).days
            ),
            'previous': _adjacent_match_entry(match, team_id, previous, standings_by_team),
            'next': _adjacent_match_entry(match, team_id, next_match, standings_by_team),
        }

    return {
        'home': side_context(match.home_team_id, home_adjacent),
        'away': side_context(match.away_team_id, away_adjacent),
    }

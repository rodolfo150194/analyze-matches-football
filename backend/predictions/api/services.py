"""Query helpers for the public read-only API (predictions/api/).

Team profile computed queries (`GET /api/teams/:id/`): xG trend over the
team's last FINISHED matches, next upcoming fixtures, recent form string,
and the team's latest `TeamStats` row. Kept out of serializers.py/views.py
so the computed queries stay thin and independently testable.
"""

from django.db.models import Q
from django.utils import timezone

from predictions.models import Match, TeamStats, TeamTrend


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


def team_form(team, limit=5):
    """Recent form string, e.g. "WWDLW" (oldest -> most recent).

    Derived from the team's last `limit` FINISHED matches, from `team`'s
    own perspective (not `Standing.form`, which nothing in this codebase
    currently populates).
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
        result = match.result
        if result is None:
            continue
        is_home = match.home_team_id == team.id
        if result == 'D':
            letters.append('D')
        elif (result == 'H') == is_home:
            letters.append('W')
        else:
            letters.append('L')
    return ''.join(letters)


def current_team_stats(team):
    """Latest `TeamStats` row for `team`'s current competition+season, or None."""
    competition = team.competition
    season = competition.current_season if competition else None
    if competition is None or season is None:
        return None

    return TeamStats.objects.filter(
        team=team, competition=competition, season=season,
    ).order_by('-calculated_at').first()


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


def _team_recent_pool(team_id, before_date, limit=TREND_FETCH_POOL):
    """`team_id`'s last `limit` FINISHED matches strictly before `before_date`, most-recent-first."""
    return list(
        Match.objects.filter(
            Q(home_team_id=team_id) | Q(away_team_id=team_id),
            status='FINISHED',
            utc_date__lt=before_date,
        ).order_by('-utc_date', '-id')[:limit]
    )


def _market_rate(pool, market):
    """Hit-rate over the last TREND_WINDOW matches in `pool` that have `market`'s fields populated.

    Returns `None` when fewer than TREND_MIN_SAMPLE such matches exist.
    """
    covered = [m for m in pool if all(getattr(m, f) is not None for f in market['fields'])]
    covered = covered[:TREND_WINDOW]
    if len(covered) < TREND_MIN_SAMPLE:
        return None
    hits = sum(1 for m in covered if market['condition'](m))
    return hits / len(covered)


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
    """`{market_key: {'rate': float|None, 'has_trend': bool}}` for every `TREND_MARKET_KEYS`."""
    pool = _team_recent_pool(team_id, before_date)

    trends = {}
    for key, market in TREND_MARKETS.items():
        rate = _market_rate(pool, market)
        trends[key] = {'rate': rate, 'has_trend': rate is not None and rate >= TREND_THRESHOLD}

    streak_type, length = _current_streak(pool, team_id)
    insufficient_sample = len(pool) < STREAK_MIN_LENGTH
    for key, kind in (('win_streak', 'win'), ('lose_streak', 'lose')):
        rate = None if insufficient_sample else (min(length / 5, 1.0) if streak_type == kind else 0.0)
        trends[key] = {'rate': rate, 'has_trend': streak_type == kind and length >= STREAK_MIN_LENGTH}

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


def compute_trends_for_matches(matches):
    """Per-match, per-market trend state for `matches` (a list/queryset of `Match`).

    `{match_id: {market_key: {'home', 'away', 'home_active', 'away_active', 'both'}}}`.
    `home`/`away` are the team's hit-rate (0-1) over its form as of that
    match's own kickoff (`match.utc_date`), `None` when the team doesn't have
    enough covered matches to judge. `home_active`/`away_active` are whether
    that side individually clears `TREND_THRESHOLD`; `both` is their AND —
    it's the "both teams" vs. "just one team" split the trend filter/legend
    is built around.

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
            key: {
                'home': home_trends[key]['rate'],
                'away': away_trends[key]['rate'],
                'home_active': home_trends[key]['has_trend'],
                'away_active': away_trends[key]['has_trend'],
                'both': home_trends[key]['has_trend'] and away_trends[key]['has_trend'],
            }
            for key in TREND_MARKET_KEYS
        }
    return output

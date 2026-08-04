"""Walk-forward lift-vs-baseline backtest for the trend/counter-trend badge (A),
plus the per-competition confidence-level calibration sweep (G, design D-8).

Pure DB-thin collector (`collect_trend_observations`) + pure aggregators
(`aggregate_lift` for A, `sweep_confidence_levels` for G), consumed by
`management/commands/backtest_trends.py`.

Deliberately does NOT import `predictions.api.services` (which pulls in
`predictions.views` via `calculate_standings`) -- the pool/rate logic below
is an intentional duplicate of `api/services.py`'s pool-then-rate approach
(`_team_recent_pool`/`_market_rate`/`TREND_MARKETS`), kept honest by the
shared golden-vector tests in `tests_ml.py`. See design D-9: this observation stream is shared
by A and G (hence the extra `match_id`/`team_id`/`season`/`side` identifying
keys beyond what `aggregate_lift` itself reads, and G's additive `hits`/`n`/
`forward_rate` keys below).
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from operator import attrgetter

from django.db.models import Q

from predictions.ml.stats import wilson_interval, z_for_confidence
from predictions.models import Match

TREND_WINDOW = 10
TREND_MIN_SAMPLE = 5
TREND_THRESHOLD = 0.7
# Matches fetched per team in one query, before filtering down to the last
# TREND_WINDOW that actually have each market's stat populated -- mirrors
# `api/services.py::TREND_FETCH_POOL`.
TREND_FETCH_POOL = 30
# Columns `_team_match_index` loads via `.only()` -- identifying/ordering
# fields plus every field any `TREND_MARKETS` entry reads below.
TREND_POOL_FIELDS = (
    'id', 'utc_date', 'home_team_id', 'away_team_id',
    'home_score', 'away_score',  # back `total_goals`/`both_teams_scored` (@property, not columns)
    'corners_home', 'corners_away',
    'yellow_cards_home', 'yellow_cards_away', 'red_cards_home', 'red_cards_away',
    'shots_on_target_home', 'shots_on_target_away',
)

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


def _team_match_index(team_ids):
    """One bulk query for every FINISHED match involving any of `team_ids`,
    grouped into a per-team list sorted by `(utc_date, id)` ascending.

    Replaces the old per-match, per-team `_team_recent_pool`/
    `_team_forward_pool` queries (O(matches) DB round trips) with a single
    query plus in-memory bisecting below (`_recent_pool_from_index`/
    `_forward_pool_from_index`). `.only()` limits columns to what
    `TREND_MARKETS` actually reads (`TREND_POOL_FIELDS`).
    """
    index = {team_id: [] for team_id in team_ids}
    matches = Match.objects.filter(
        Q(home_team_id__in=team_ids) | Q(away_team_id__in=team_ids),
        status='FINISHED',
    ).order_by('utc_date', 'id').only(*TREND_POOL_FIELDS)
    for match in matches:
        if match.home_team_id in index:
            index[match.home_team_id].append(match)
        if match.away_team_id in index:
            index[match.away_team_id].append(match)
    return index


def _recent_pool_from_index(team_matches, before_date, limit=TREND_FETCH_POOL):
    """Last `limit` matches strictly before `before_date`, most-recent-first,
    sliced out of `team_matches` (ascending, from `_team_match_index`) --
    same result as the old `_team_recent_pool` query, all-venue only.
    """
    idx = bisect_left(team_matches, before_date, key=attrgetter('utc_date'))
    return list(reversed(team_matches[:idx][-limit:]))


def _market_rate(pool, market):
    """Hit-rate over the last TREND_WINDOW matches in `pool` that have `market`'s fields populated.

    Direct duplicate of `api/services.py::_market_rate` -- see module
    docstring. Returns `(rate, hits, n)`; `rate`/`hits` are `None` when
    fewer than TREND_MIN_SAMPLE such matches exist.
    """
    covered = [m for m in pool if all(getattr(m, f) is not None for f in market['fields'])]
    covered = covered[:TREND_WINDOW]
    n = len(covered)
    if n < TREND_MIN_SAMPLE:
        return None, None, n
    hits = sum(1 for m in covered if market['condition'](m))
    return hits / n, hits, n


def _forward_pool_from_index(team_matches, after_date, limit=TREND_FETCH_POOL):
    """Next `limit` matches strictly after `after_date`, soonest-first, out
    of the same `team_matches` index -- same result as the old
    `_team_forward_pool` query. Forward-window counterpart consumed by G's
    ground truth (design D-8): "these two teams' true rates differ",
    checked against what actually happens AFTER the fire event, never the
    fired match's own single (ambiguous, for a joint market) result.
    """
    idx = bisect_right(team_matches, after_date, key=attrgetter('utc_date'))
    return team_matches[idx:idx + limit]


def _forward_market_rate(pool, market):
    """G's forward ground-truth rate: identical TREND_WINDOW/TREND_MIN_SAMPLE-gated
    computation as `_market_rate`, applied to a forward-oriented (soonest-first)
    pool instead of a backward one. Returns `(rate, hits, n)`."""
    return _market_rate(pool, market)


def collect_trend_observations(start_date, end_date, competitions=None, markets=None,
                                threshold=TREND_THRESHOLD):
    """Walk-forward observations for every FINISHED match in `[start_date, end_date]`.

    For each match M and each side (home/away), the trend "fires" when that
    team's hit-rate over its pool STRICTLY BEFORE `M.utc_date` (never M
    itself, never a later match) is `>= threshold`. The "ground truth" for A
    is whether `market`'s condition actually held in M's OWN result (never a
    later match's result -- no forward-window lookup here, "next match" for
    the pool literally means M itself). Observations where the pool has
    fewer than TREND_MIN_SAMPLE covered matches (fired state undecidable) or
    where M itself is missing the market's required fields (ground truth
    undecidable) are skipped entirely -- never guessed as a `False`.

    `competitions` filters by `Competition.code` (default: all); `markets`
    filters by `TREND_MARKETS` key (default: all). `threshold` overrides the
    "fired" cutoff (default `TREND_THRESHOLD`), for `backtest_trends
    --threshold` sensitivity sweeps.

    Returns a list of `{'match_id', 'competition_id', 'season', 'market',
    'side', 'team_id', 'fired', 'hit', 'hits', 'n', 'forward_rate',
    'forward_hits', 'forward_n'}` dicts (pure data, no DB objects) --
    `aggregate_lift` (A) reads only `fired`/`hit`. `hits`/`n` (the
    before-pool, additive per design D-9) let G's `sweep_confidence_levels`
    recompute Wilson CIs at arbitrary candidate confidence levels without
    re-querying; `forward_rate`/`forward_hits`/`forward_n` are G's own
    ground truth (design D-8) -- `None` when that side's forward
    TREND_WINDOW pool is undersampled.
    """
    markets_to_use = {
        key: market for key, market in TREND_MARKETS.items()
        if markets is None or key in markets
    }

    qs = Match.objects.filter(
        status='FINISHED', utc_date__gte=start_date, utc_date__lte=end_date,
    )
    if competitions:
        qs = qs.filter(competition__code__in=competitions)
    matches = list(qs.order_by('utc_date', 'id'))

    # One bulk query for every team's full FINISHED history (see
    # `_team_match_index`), replacing the old per-match/per-team DB round
    # trips with in-memory bisecting below.
    team_ids = {
        team_id for match in matches for team_id in (match.home_team_id, match.away_team_id)
    }
    team_index = _team_match_index(team_ids)

    observations = []
    for match in matches:
        for side, team_id in (('home', match.home_team_id), ('away', match.away_team_id)):
            team_matches = team_index[team_id]
            pool = _recent_pool_from_index(team_matches, match.utc_date)
            forward_pool = _forward_pool_from_index(team_matches, match.utc_date)

            for market_key, market in markets_to_use.items():
                if not all(getattr(match, f) is not None for f in market['fields']):
                    continue  # ground truth undecidable for this match/market

                rate, hits, n = _market_rate(pool, market)
                if rate is None:
                    continue  # fired state undecidable (insufficient pool)

                forward_rate, forward_hits, forward_n = _forward_market_rate(forward_pool, market)

                observations.append({
                    'match_id': match.id,
                    'competition_id': match.competition_id,
                    'season': match.season,
                    'market': market_key,
                    'side': side,
                    'team_id': team_id,
                    'fired': rate >= threshold,
                    'hit': bool(market['condition'](match)),
                    'hits': hits,
                    'n': n,
                    'forward_rate': forward_rate,
                    'forward_hits': forward_hits,
                    'forward_n': forward_n,
                })

    return observations


def aggregate_lift(observations, by_competition=False):
    """Pure aggregation over `collect_trend_observations`-shaped dicts. No DB access.

    Per market (and additionally per `competition_id` when `by_competition`
    is `True`), computes:
      - `baseline`: unconditional hit-rate over every observation in the group
      - `precision`: hit-rate restricted to `fired=True` observations
      - `lift`: `precision - baseline`
      - `events`/`fired_events`: total observations / fired ("decidable
        fire") observations in the group -- the gate `backtest_trends`'
        `--min-events` checks against `fired_events`.

    `baseline == 0.0` (the market never hits in this sample) is a valid
    value, not an error -- `lift` then simply equals `precision`. A group
    with zero fired observations reports `precision=None`/`lift=None`
    (nothing to measure) while `baseline` is still reported.
    """
    groups = {}
    for obs in observations:
        key = (obs['market'], obs['competition_id']) if by_competition else (obs['market'],)
        groups.setdefault(key, []).append(obs)

    result = {}
    for key, group_obs in groups.items():
        n = len(group_obs)
        baseline = sum(1 for o in group_obs if o['hit']) / n

        fired_obs = [o for o in group_obs if o['fired']]
        fired_n = len(fired_obs)
        if fired_n == 0:
            precision = None
            lift = None
        else:
            precision = sum(1 for o in fired_obs if o['hit']) / fired_n
            lift = precision - baseline

        entry = {
            'events': n,
            'fired_events': fired_n,
            'baseline': baseline,
            'precision': precision,
            'lift': lift,
        }

        if by_competition:
            market, competition_id = key
            result.setdefault(market, {})[competition_id] = entry
        else:
            (market,) = key
            result[market] = entry

    return result


def _pair_by_match_and_market(observations):
    """Groups `collect_trend_observations`-shaped dicts by `(match_id, market)`,
    keeping only groups that have BOTH a `home` and an `away` side -- an
    unpaired side (the other side's before-pool was undecidable and
    skipped at collection time) can't be compared, so it's dropped."""
    groups = {}
    for obs in observations:
        groups.setdefault((obs['match_id'], obs['market']), {})[obs['side']] = obs
    return [
        (sides['home'], sides['away'])
        for sides in groups.values()
        if 'home' in sides and 'away' in sides
    ]


def sweep_confidence_levels(observations, levels, min_events):
    """G: per-competition confidence-level calibration sweep (design D-8).

    Pure -- consumes the SAME `collect_trend_observations`-shaped list as
    `aggregate_lift`, but reads the extended `hits`/`n` (before-pool) and
    `forward_rate` (ground truth) keys instead of `fired`/`hit` (A's
    fields, untouched here). Pools observations across every market (design
    D-6: calibration is market-agnostic, competition-level) -- callers
    filter `observations` to a single competition (+season) before calling
    this.

    For each candidate confidence level `c` in `levels`:
      - home/away sides of the same `(match_id, market)` are paired (see
        `_pair_by_match_and_market`); unpaired groups are skipped.
      - the badge "fires" at `c` when the two sides' Wilson CIs (recomputed
        at `z_for_confidence(c)` from `hits`/`n` -- never re-queried) don't
        overlap. The side with the higher lower bound is the "high" side,
        the other is "low".
      - ground truth is each side's `forward_rate` (already computed by
        `collect_trend_observations` over its next TREND_WINDOW finished
        matches); a hit is `high.forward_rate > low.forward_rate` (strict).
        Either side's `forward_rate` missing -> undecidable, excluded from
        precision's numerator AND denominator entirely.
      - non-firing pairs feed `baseline_precision`: the naive point
        estimate (higher past rate = pseudo-high) applied to the SAME
        ground-truth rule -- "what the badge would score with no CI at
        all". Equal past rates -> indecidable (can't pick a side),
        excluded the same way. `baseline_precision` is `0.0` when no
        non-firing pair is decidable at that level (no data to measure).

    `lift = precision - baseline_precision`. Candidate levels with fewer
    than `min_events` decidable fires are dropped entirely. Selection is
    `argmax(lift)` among the remaining candidates; ties resolve to the
    LOWEST confidence level (spec: more fires, less conservative). No
    candidate qualifying returns `None`.
    """
    pairs = _pair_by_match_and_market(observations)
    matches_evaluated = len(pairs)

    candidates = []
    for level in levels:
        z = z_for_confidence(level)
        hits = 0
        decidable_fires = 0
        baseline_hits = 0
        baseline_decidable = 0

        for home, away in pairs:
            home_lower, home_upper = wilson_interval(home['hits'], home['n'], z)
            away_lower, away_upper = wilson_interval(away['hits'], away['n'], z)

            if home_lower > away_upper:
                fired, high, low = True, home, away
            elif away_lower > home_upper:
                fired, high, low = True, away, home
            else:
                fired = False

            if fired:
                if high['forward_rate'] is None or low['forward_rate'] is None:
                    continue  # undecidable ground truth -- excluded entirely
                decidable_fires += 1
                if high['forward_rate'] > low['forward_rate']:
                    hits += 1
            else:
                home_rate = home['hits'] / home['n']
                away_rate = away['hits'] / away['n']
                if home_rate == away_rate:
                    continue  # indecidable high/low -- excluded entirely
                pseudo_high, pseudo_low = (home, away) if home_rate > away_rate else (away, home)
                if pseudo_high['forward_rate'] is None or pseudo_low['forward_rate'] is None:
                    continue
                baseline_decidable += 1
                if pseudo_high['forward_rate'] > pseudo_low['forward_rate']:
                    baseline_hits += 1

        if decidable_fires < min_events:
            continue

        precision = hits / decidable_fires
        baseline_precision = baseline_hits / baseline_decidable if baseline_decidable else 0.0

        candidates.append({
            'confidence_level': level,
            'z': z,
            'precision': precision,
            'baseline_precision': baseline_precision,
            'lift': precision - baseline_precision,
            'events': decidable_fires,
            'matches_evaluated': matches_evaluated,
        })

    if not candidates:
        return None

    max_lift = max(c['lift'] for c in candidates)
    return min(
        (c for c in candidates if c['lift'] == max_lift),
        key=lambda c: c['confidence_level'],
    )

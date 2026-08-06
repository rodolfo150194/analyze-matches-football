"""
Pure iterative-proportional-fitting (IPF) math for per-team, per-venue
market rates (Fase 2 "market-rates-engine", Slice B).

No Django import here (same pure-math boundary as ml/count_markets.py and
ml/gaussian_markets.py): this module (and anything it imports) must never
import ml/predictor.py, ml/ensemble.py, ml/model_store.py, or
predictions.models.

Model: `mu_home = league_home_avg * attack_home[H] * defense_away[A]`,
`mu_away = league_away_avg * attack_away[A] * defense_home[H]` (design's
symmetric formula). `league_home_avg`/`league_away_avg` are fixed anchors
computed once from the raw data, never re-estimated across passes.

Shrinkage `(n*p_raw + m)/(n+m)` is applied INSIDE every pass, immediately
after each per-team parameter update (design D1) -- shrinking once after
the loop, or rescaling globally afterward, would make the reproduction
gate pass by arithmetic instead of by fit. Fixed pass count (design D2),
no convergence tolerance; teams are iterated in sorted-id order so a given
`(rows, market_key, passes, shrink_m)` input is always byte-identical.
"""
from __future__ import annotations

MARKETS = ('goals', 'corners', 'shots', 'sot', 'cards')

_MIN_DENOM = 1e-9


def fit_market_rates(rows, market_key, passes=8, shrink_m=5.0):
    """
    `rows`: iterable of flat dicts `{home_team_id, away_team_id, home_value,
    away_value}`.

    Returns `{'market_key', 'league_home_avg', 'league_away_avg',
    'teams': {team_id: {'home': {'attack', 'defense', 'matches'},
                         'away': {...}}}}`.

    Empty `rows` -> zero averages and empty `teams`. A venue with no
    matches for a team yields no entry for that venue. A parameter whose
    IPF denominator is `<= 1e-9` is left untouched (stays at its 1.0
    default) instead of dividing by (near) zero.
    """
    rows = list(rows)
    n_rows = len(rows)

    if n_rows == 0:
        return {
            'market_key': market_key,
            'league_home_avg': 0.0,
            'league_away_avg': 0.0,
            'teams': {},
        }

    league_home_avg = sum(r['home_value'] for r in rows) / n_rows
    league_away_avg = sum(r['away_value'] for r in rows) / n_rows

    team_ids = sorted({r['home_team_id'] for r in rows} | {r['away_team_id'] for r in rows})

    home_matches = {t: [] for t in team_ids}
    away_matches = {t: [] for t in team_ids}
    for r in rows:
        home_matches[r['home_team_id']].append(r)
        away_matches[r['away_team_id']].append(r)

    attack_home = {t: 1.0 for t in team_ids}
    defense_home = {t: 1.0 for t in team_ids}
    attack_away = {t: 1.0 for t in team_ids}
    defense_away = {t: 1.0 for t in team_ids}

    def shrink(raw, n):
        return (n * raw + shrink_m) / (n + shrink_m)

    for _ in range(passes):
        for team_id in team_ids:
            h_matches = home_matches[team_id]
            n_h = len(h_matches)
            if n_h:
                actual_scored = sum(r['home_value'] for r in h_matches)
                denom_attack = sum(
                    league_home_avg * defense_away[r['away_team_id']] for r in h_matches
                )
                if denom_attack > _MIN_DENOM:
                    attack_home[team_id] = shrink(actual_scored / denom_attack, n_h)

                actual_conceded = sum(r['away_value'] for r in h_matches)
                denom_defense = sum(
                    league_away_avg * attack_away[r['away_team_id']] for r in h_matches
                )
                if denom_defense > _MIN_DENOM:
                    defense_home[team_id] = shrink(actual_conceded / denom_defense, n_h)

            a_matches = away_matches[team_id]
            n_a = len(a_matches)
            if n_a:
                actual_scored = sum(r['away_value'] for r in a_matches)
                denom_attack = sum(
                    league_away_avg * defense_home[r['home_team_id']] for r in a_matches
                )
                if denom_attack > _MIN_DENOM:
                    attack_away[team_id] = shrink(actual_scored / denom_attack, n_a)

                actual_conceded = sum(r['home_value'] for r in a_matches)
                denom_defense = sum(
                    league_home_avg * attack_home[r['home_team_id']] for r in a_matches
                )
                if denom_defense > _MIN_DENOM:
                    defense_away[team_id] = shrink(actual_conceded / denom_defense, n_a)

    teams = {}
    for team_id in team_ids:
        entry = {}
        if home_matches[team_id]:
            entry['home'] = {
                'attack': attack_home[team_id],
                'defense': defense_home[team_id],
                'matches': len(home_matches[team_id]),
            }
        if away_matches[team_id]:
            entry['away'] = {
                'attack': attack_away[team_id],
                'defense': defense_away[team_id],
                'matches': len(away_matches[team_id]),
            }
        teams[team_id] = entry

    return {
        'market_key': market_key,
        'league_home_avg': league_home_avg,
        'league_away_avg': league_away_avg,
        'teams': teams,
    }

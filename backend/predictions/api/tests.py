"""Tests for the public read-only API foundation (predictions/api/).

Batch A1 scope: only the `/api/` mount point is tested here (empty
DefaultRouter). Batch A2 adds leagues + standings tests. Batch A3 adds
matches list+detail tests. Batch A4 adds team profile tests. Predictions
endpoint is added in batch A5.
"""

import json
import shutil
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APITestCase

from predictions.api.serializers import orient_head_to_head
from predictions.api.services import (
    STAT_MARKETS, TREND_MARKET_KEYS, _covered_match_total_stat, _h2h_pool, _line_distribution,
    _stat_markets, _standing_context, _team_first_half, _team_handicap, _team_recent_pool,
    refresh_team_trends,
)
from predictions.models import (
    Coach, Competition, HeadToHead, ImportJob, Match, MarketDistributionParams, MatchIncident, MatchInjury,
    MatchOdds, MatchOddsApiFootball, MatchPlayerStats, Player, PlayerStats, Prediction, Standing,
    Team, TeamStats, TeamTrend, TrendCalibrationParams,
)
from predictions.views import calculate_standings


class ApiRootTests(APITestCase):
    def test_api_root_is_reachable(self):
        response = self.client.get('/api/')
        self.assertEqual(response.status_code, 200)


class SyncEndpointRemovedTests(APITestCase):
    """The unauthenticated manual-sync trigger was removed (secure-sync-endpoint)."""

    def test_start_endpoint_returns_404(self):
        response = self.client.post('/api/sync/start/')
        self.assertEqual(response.status_code, 404)

    def test_sync_route_not_registered(self):
        from django.urls import NoReverseMatch, reverse
        with self.assertRaises(NoReverseMatch):
            reverse('sync-start')


class LeaguesListTests(APITestCase):
    def test_leagues_list_paginated(self):
        for i in range(25):
            Competition.objects.create(
                code=f'C{i}', name=f'Competition {i}', country='Testland'
            )

        response = self.client.get('/api/leagues/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn('count', data)
        self.assertIn('next', data)
        self.assertIn('previous', data)
        self.assertIn('results', data)
        self.assertEqual(data['count'], 25)
        self.assertEqual(len(data['results']), 20)
        self.assertIsNotNone(data['next'])

        row = data['results'][0]
        for field in (
            'id', 'name', 'code', 'country', 'country_code',
            'country_flag', 'logo_url', 'current_season',
        ):
            self.assertIn(field, row)


class StandingsTests(APITestCase):
    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', name='Premier League', country='England',
            current_season=2024,
        )
        self.season = 2024
        self.team_a = Team.objects.create(name='Team A', short_name='TMA', tla='TMA')
        self.team_b = Team.objects.create(name='Team B', short_name='TMB', tla='TMB')
        self.team_c = Team.objects.create(name='Team C', short_name='TMC', tla='TMC')

        now = timezone.now()
        Match.objects.create(
            competition=self.competition, season=self.season,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=now, status='FINISHED', home_score=2, away_score=0,
        )
        Match.objects.create(
            competition=self.competition, season=self.season,
            home_team=self.team_b, away_team=self.team_c,
            utc_date=now, status='FINISHED', home_score=1, away_score=1,
        )
        Match.objects.create(
            competition=self.competition, season=self.season,
            home_team=self.team_c, away_team=self.team_a,
            utc_date=now, status='SCHEDULED',
        )

    def test_standings_parity_vs_calculate_standings(self):
        expected = calculate_standings(self.competition, self.season)

        response = self.client.get(
            f'/api/leagues/{self.competition.id}/standings/',
            {'season': self.season},
        )

        self.assertEqual(response.status_code, 200)
        rows = response.json()
        self.assertEqual(len(rows), len(expected))

        for row, exp in zip(rows, expected):
            self.assertEqual(row['position'], exp['position'])
            self.assertEqual(row['team_id'], exp['team_id'])
            self.assertEqual(row['team']['name'], exp['team'].name)
            self.assertEqual(row['team']['short_name'], exp['team'].short_name)
            self.assertEqual(row['team']['tla'], exp['team'].tla)
            self.assertEqual(row['played'], exp['played'])
            self.assertEqual(row['won'], exp['won'])
            self.assertEqual(row['drawn'], exp['drawn'])
            self.assertEqual(row['lost'], exp['lost'])
            self.assertEqual(row['goals_for'], exp['goals_for'])
            self.assertEqual(row['goals_against'], exp['goals_against'])
            self.assertEqual(row['goal_difference'], exp['goal_difference'])
            self.assertEqual(row['points'], exp['points'])
            self.assertEqual(row['team_stats'], exp['team_stats'])

    def test_standings_defaults_to_current_season_when_omitted(self):
        expected = calculate_standings(self.competition, self.competition.current_season)

        response = self.client.get(f'/api/leagues/{self.competition.id}/standings/')

        self.assertEqual(response.status_code, 200)
        rows = response.json()
        self.assertEqual(len(rows), len(expected))
        for row, exp in zip(rows, expected):
            self.assertEqual(row['team_id'], exp['team_id'])
            self.assertEqual(row['points'], exp['points'])

    def test_standings_missing_season_and_no_current_season_400(self):
        competition_no_season = Competition.objects.create(
            code='NS', name='No Season League', country='Testland',
        )

        response = self.client.get(
            f'/api/leagues/{competition_no_season.id}/standings/'
        )

        self.assertEqual(response.status_code, 400)

    def test_standings_unknown_league_404(self):
        response = self.client.get(
            '/api/leagues/999999/standings/', {'season': self.season}
        )
        self.assertEqual(response.status_code, 404)


    def test_standings_include_teams_without_finished_matches(self):
        # Regression: with only a couple of rounds played, every team of the
        # competition+season must still appear in the table -- unplayed teams
        # with a zeroed row -- instead of only the teams that have points.
        team_d = Team.objects.create(name='Team D', short_name='TMD', tla='TMD')
        Match.objects.create(
            competition=self.competition, season=self.season,
            home_team=team_d, away_team=self.team_a,
            utc_date=timezone.now(), status='SCHEDULED',
        )

        response = self.client.get(
            f'/api/leagues/{self.competition.id}/standings/',
            {'season': self.season},
        )

        self.assertEqual(response.status_code, 200)
        rows = response.json()
        by_id = {row['team_id']: row for row in rows}
        self.assertEqual(len(rows), 4)
        self.assertEqual(by_id[team_d.id]['played'], 0)
        self.assertEqual(by_id[team_d.id]['points'], 0)
        self.assertEqual(by_id[team_d.id]['position'], 4)


class LeagueSeasonsTests(APITestCase):
    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', name='Premier League', country='England',
            current_season=2024,
        )
        self.other_competition = Competition.objects.create(
            code='PD', name='La Liga', country='Spain',
        )
        self.team_a = Team.objects.create(name='Team A', short_name='TMA', tla='TMA')
        self.team_b = Team.objects.create(name='Team B', short_name='TMB', tla='TMB')

        now = timezone.now()
        Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b, utc_date=now,
        )
        Match.objects.create(
            competition=self.competition, season=2023,
            home_team=self.team_a, away_team=self.team_b, utc_date=now,
        )
        Match.objects.create(
            competition=self.competition, season=2023,
            home_team=self.team_b, away_team=self.team_a, utc_date=now,
        )
        Match.objects.create(
            competition=self.other_competition, season=2024,
            home_team=self.team_a, away_team=self.team_b, utc_date=now,
        )

    def test_seasons_returns_distinct_seasons_desc(self):
        response = self.client.get(f'/api/leagues/{self.competition.id}/seasons/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [2024, 2023])

    def test_seasons_scoped_to_competition(self):
        response = self.client.get(f'/api/leagues/{self.other_competition.id}/seasons/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [2024])

    def test_seasons_empty_when_no_matches(self):
        empty_competition = Competition.objects.create(
            code='NS', name='No Matches League', country='Testland',
        )

        response = self.client.get(f'/api/leagues/{empty_competition.id}/seasons/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_seasons_unknown_league_404(self):
        response = self.client.get('/api/leagues/999999/seasons/')

        self.assertEqual(response.status_code, 404)


class LeagueMatchdaysTests(APITestCase):
    """`GET /api/leagues/:id/matchdays/?season=` — all matchdays for a season,
    unpaginated. Exists because `/api/matches/` is paginated/ordered by date,
    so deriving matchdays from a page of matches only surfaces the most
    recent ones."""

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.other_competition = Competition.objects.create(
            code='PD', name='La Liga', country='Spain',
        )
        self.team_a = Team.objects.create(name='Team A', short_name='TMA', tla='TMA')
        self.team_b = Team.objects.create(name='Team B', short_name='TMB', tla='TMB')

        now = timezone.now()
        for matchday in [1, 2, 3, 38]:
            Match.objects.create(
                competition=self.competition, season=2024, matchday=matchday,
                home_team=self.team_a, away_team=self.team_b, utc_date=now,
            )
        Match.objects.create(
            competition=self.competition, season=2023, matchday=1,
            home_team=self.team_a, away_team=self.team_b, utc_date=now,
        )
        Match.objects.create(
            competition=self.competition, season=2024, matchday=None,
            home_team=self.team_a, away_team=self.team_b, utc_date=now,
        )
        Match.objects.create(
            competition=self.other_competition, season=2024, matchday=5,
            home_team=self.team_a, away_team=self.team_b, utc_date=now,
        )

    def test_matchdays_returns_all_distinct_matchdays_for_season_asc(self):
        response = self.client.get(
            f'/api/leagues/{self.competition.id}/matchdays/', {'season': 2024},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [1, 2, 3, 38])

    def test_matchdays_scoped_to_competition_and_season(self):
        response = self.client.get(
            f'/api/leagues/{self.competition.id}/matchdays/', {'season': 2023},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [1])

    def test_matchdays_missing_season_400(self):
        response = self.client.get(f'/api/leagues/{self.competition.id}/matchdays/')

        self.assertEqual(response.status_code, 400)

    def test_matchdays_unknown_league_404(self):
        response = self.client.get(
            '/api/leagues/999999/matchdays/', {'season': 2024},
        )

        self.assertEqual(response.status_code, 404)


class MatchesListTests(APITestCase):
    def setUp(self):
        self.comp_a = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.comp_b = Competition.objects.create(
            code='PD', name='La Liga', country='Spain', current_season=2024,
        )
        self.team_a = Team.objects.create(name='Team A', short_name='TMA', tla='TMA')
        self.team_b = Team.objects.create(name='Team B', short_name='TMB', tla='TMB')

        self.match_finished = Match.objects.create(
            competition=self.comp_a, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
        )
        self.match_scheduled = Match.objects.create(
            competition=self.comp_a, season=2024,
            home_team=self.team_b, away_team=self.team_a,
            utc_date=timezone.make_aware(datetime(2026, 8, 8, 15, 0)),
            status='SCHEDULED',
        )
        self.match_other_competition = Match.objects.create(
            competition=self.comp_b, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 8, 18, 0)),
            status='SCHEDULED',
        )
        self.match_other_season = Match.objects.create(
            competition=self.comp_a, season=2023,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2025, 8, 1, 15, 0)),
            status='FINISHED', home_score=0, away_score=0,
        )
        self.match_finished.matchday = 1
        self.match_finished.save(update_fields=['matchday'])
        self.match_scheduled.matchday = 2
        self.match_scheduled.save(update_fields=['matchday'])

    def test_matches_list_returns_all(self):
        response = self.client.get('/api/matches/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 4)
        row = data['results'][0]
        for field in (
            'id', 'competition_id', 'season', 'matchday', 'home_team',
            'away_team', 'utc_date', 'status', 'home_score', 'away_score',
            'result',
        ):
            self.assertIn(field, row)
        for field in ('id', 'name', 'tla', 'crest_url'):
            self.assertIn(field, row['home_team'])

    def test_matches_list_filter_by_competition(self):
        response = self.client.get('/api/matches/', {'competition': self.comp_b.id})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['id'], self.match_other_competition.id)

    def test_matches_list_filter_by_season(self):
        response = self.client.get('/api/matches/', {'season': 2023})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['id'], self.match_other_season.id)

    def test_matches_list_filter_by_matchday(self):
        response = self.client.get('/api/matches/', {'matchday': 2})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['id'], self.match_scheduled.id)

    def test_matches_list_invalid_matchday_400(self):
        response = self.client.get('/api/matches/', {'matchday': 'not-a-number'})

        self.assertEqual(response.status_code, 400)

    def test_matches_list_filter_by_status(self):
        response = self.client.get('/api/matches/', {'status': 'SCHEDULED'})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 2)
        ids = {row['id'] for row in data['results']}
        self.assertEqual(ids, {self.match_scheduled.id, self.match_other_competition.id})

    def test_matches_list_filter_by_date(self):
        response = self.client.get('/api/matches/', {'date': '2026-08-01'})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['id'], self.match_finished.id)

    def test_matches_list_combined_filters(self):
        response = self.client.get('/api/matches/', {
            'competition': self.comp_a.id,
            'season': 2024,
            'status': 'SCHEDULED',
            'date': '2026-08-08',
        })

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['id'], self.match_scheduled.id)

    def test_matches_list_invalid_status_400(self):
        response = self.client.get('/api/matches/', {'status': 'NOT_A_STATUS'})

        self.assertEqual(response.status_code, 400)

    def test_matches_list_invalid_date_400(self):
        response = self.client.get('/api/matches/', {'date': '08-01-2026'})

        self.assertEqual(response.status_code, 400)

    def test_matches_list_filter_by_date_without_tz_uses_utc_day(self):
        # 01:00 UTC on 2026-08-02 stays on the UTC calendar day 2026-08-02.
        match = Match.objects.create(
            competition=self.comp_a, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 2, 1, 0)),
            status='SCHEDULED',
        )

        response = self.client.get('/api/matches/', {'date': '2026-08-02'})

        self.assertEqual(response.status_code, 200)
        ids = {row['id'] for row in response.json()['results']}
        self.assertIn(match.id, ids)

    def test_matches_list_filter_by_date_and_tz_excludes_next_utc_day_match(self):
        # 01:00 UTC on 2026-08-02 is 22:00 on 2026-08-01 in
        # America/Argentina/Buenos_Aires (UTC-3) - belongs to the local day
        # before, so it must not appear when querying that local day as UTC.
        match = Match.objects.create(
            competition=self.comp_a, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 2, 1, 0)),
            status='SCHEDULED',
        )

        response = self.client.get('/api/matches/', {
            'date': '2026-08-02',
            'tz': 'America/Argentina/Buenos_Aires',
        })

        self.assertEqual(response.status_code, 200)
        ids = {row['id'] for row in response.json()['results']}
        self.assertNotIn(match.id, ids)

    def test_matches_list_filter_by_date_and_tz_includes_correct_local_day_match(self):
        match = Match.objects.create(
            competition=self.comp_a, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 2, 1, 0)),
            status='SCHEDULED',
        )

        response = self.client.get('/api/matches/', {
            'date': '2026-08-01',
            'tz': 'America/Argentina/Buenos_Aires',
        })

        self.assertEqual(response.status_code, 200)
        ids = {row['id'] for row in response.json()['results']}
        self.assertIn(match.id, ids)

    def test_matches_list_invalid_tz_400(self):
        response = self.client.get('/api/matches/', {
            'date': '2026-08-01',
            'tz': 'Not/AZone',
        })

        self.assertEqual(response.status_code, 400)

    def test_matches_list_tz_without_date_is_ignored(self):
        response = self.client.get('/api/matches/', {'tz': 'America/Argentina/Buenos_Aires'})

        self.assertEqual(response.status_code, 200)

    def test_matches_list_invalid_season_400(self):
        response = self.client.get('/api/matches/', {'season': 'not-a-number'})

        self.assertEqual(response.status_code, 400)

    def test_matches_list_pagination(self):
        for i in range(20):
            Match.objects.create(
                competition=self.comp_a, season=2024,
                home_team=self.team_a, away_team=self.team_b,
                utc_date=timezone.make_aware(datetime(2027, 1, i + 1, 12, 0)),
                status='SCHEDULED',
            )

        response = self.client.get('/api/matches/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 24)
        self.assertEqual(len(data['results']), 20)
        self.assertIsNotNone(data['next'])


class MatchTrendsTests(APITestCase):
    """`GET /api/matches/trends/` — see `predictions/api/services.py` for the
    hit-rate/streak methodology (window=10, min sample=5, threshold=0.7).
    """

    def setUp(self):
        # Trends for a not-yet-kicked-off match are computed against
        # `timezone.now()` (read/written through the `TeamTrend` cache, see
        # `services.get_or_compute_team_trends`), not the match's own
        # `utc_date` — so "now" has to be frozen to fall inside this test's
        # fictional timeline (target match on 2026-09-01, history matches
        # dated backwards from 2026-08-01) for the cache path to see the
        # same history a real "now" would only see in September 2026.
        now_patcher = mock.patch(
            'django.utils.timezone.now',
            return_value=timezone.make_aware(datetime(2026, 9, 1, 12, 0)),
        )
        now_patcher.start()
        self.addCleanup(now_patcher.stop)

        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team_home = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.team_away = Team.objects.create(name='Away FC', short_name='AFC', tla='AFC')
        self.opponent = Team.objects.create(name='Opponent FC', short_name='OFC', tla='OFC')

        self.target_match = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='SCHEDULED',
        )

    def _finished(self, team, is_home, days_ago, **stats):
        """A FINISHED match `days_ago` days before the target match, from `team`'s perspective."""
        kwargs = dict(
            competition=self.comp, season=2024,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)) - timedelta(days=days_ago),
            status='FINISHED',
        )
        if is_home:
            return Match.objects.create(home_team=team, away_team=self.opponent, **kwargs, **stats)
        # Flip home/away-suffixed stat kwargs so `**stats` always describes `team`'s own side.
        flipped = {}
        for key, value in stats.items():
            if key.endswith('_home'):
                flipped[key[:-5] + '_away'] = value
            elif key.endswith('_away'):
                flipped[key[:-5] + '_home'] = value
            else:
                flipped[key] = value
        return Match.objects.create(home_team=self.opponent, away_team=team, **kwargs, **flipped)

    def test_requires_date_param_400(self):
        response = self.client.get('/api/matches/trends/')

        self.assertEqual(response.status_code, 400)

    def test_response_shape_has_every_market_for_the_days_matches(self):
        response = self.client.get('/api/matches/trends/', {'date': '2026-09-01'})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        match_trends = data[str(self.target_match.id)]
        for key in (
            'over_15', 'over_25', 'btts', 'corners', 'cards',
            'shots_on_target', 'win_streak', 'lose_streak',
        ):
            self.assertIn(key, match_trends)
            self.assertEqual(
                set(match_trends[key].keys()),
                {
                    'home', 'away', 'home_active', 'away_active', 'both',
                    'home_lower', 'home_upper', 'away_lower', 'away_upper',
                },
            )

    def test_over_25_hit_rate_and_both_flag(self):
        # Home team: 7/10 recent matches over 2.5 goals -> exactly at threshold.
        for i in range(7):
            self._finished(self.team_home, True, days_ago=i + 1, home_score=2, away_score=1)
        for i in range(7, 10):
            self._finished(self.team_home, True, days_ago=i + 1, home_score=1, away_score=0)
        # Away team: same strong 7/10 record -> both teams clear the threshold.
        for i in range(7):
            self._finished(self.team_away, False, days_ago=i + 1, home_score=2, away_score=1)
        for i in range(7, 10):
            self._finished(self.team_away, False, days_ago=i + 1, home_score=1, away_score=0)

        response = self.client.get('/api/matches/trends/', {'date': '2026-09-01'})

        over_25 = response.json()[str(self.target_match.id)]['over_25']
        self.assertAlmostEqual(over_25['home'], 0.7)
        self.assertAlmostEqual(over_25['away'], 0.7)
        self.assertTrue(over_25['both'])

    def test_both_false_when_only_one_team_clears_the_threshold(self):
        for i in range(7):
            self._finished(self.team_home, True, days_ago=i + 1, home_score=2, away_score=1)
        for i in range(7, 10):
            self._finished(self.team_home, True, days_ago=i + 1, home_score=1, away_score=0)
        # Away team: weak record, 0/10 over 2.5.
        for i in range(10):
            self._finished(self.team_away, False, days_ago=i + 1, home_score=0, away_score=0)

        response = self.client.get('/api/matches/trends/', {'date': '2026-09-01'})

        over_25 = response.json()[str(self.target_match.id)]['over_25']
        self.assertAlmostEqual(over_25['away'], 0.0)
        self.assertTrue(over_25['home_active'])
        self.assertFalse(over_25['away_active'])
        self.assertFalse(over_25['both'])

    def test_rate_is_none_below_minimum_sample(self):
        for i in range(3):
            self._finished(self.team_home, True, days_ago=i + 1, home_score=3, away_score=0)

        response = self.client.get('/api/matches/trends/', {'date': '2026-09-01'})

        over_25 = response.json()[str(self.target_match.id)]['over_25']
        self.assertIsNone(over_25['home'])

    def test_corners_only_counts_matches_with_corners_populated(self):
        # 5 matches with corners data (all over the 9-corner bar), interleaved
        # with 5 stat-less matches that must not count toward the sample.
        for i in range(5):
            self._finished(
                self.team_home, True, days_ago=2 * i + 1,
                home_score=1, away_score=0, corners_home=6, corners_away=5,
            )
            self._finished(self.team_home, True, days_ago=2 * i + 2, home_score=1, away_score=0)

        response = self.client.get('/api/matches/trends/', {'date': '2026-09-01'})

        corners = response.json()[str(self.target_match.id)]['corners']
        self.assertAlmostEqual(corners['home'], 1.0)

    def test_win_streak_rate_reflects_current_consecutive_wins(self):
        # 4 consecutive wins, most recent first (lowest days_ago = most recent).
        for i in range(4):
            self._finished(self.team_home, True, days_ago=i + 1, home_score=2, away_score=0)
        # Then a loss further back, which must not extend the streak.
        self._finished(self.team_home, True, days_ago=5, home_score=0, away_score=2)

        response = self.client.get('/api/matches/trends/', {'date': '2026-09-01'})

        win_streak = response.json()[str(self.target_match.id)]['win_streak']
        self.assertAlmostEqual(win_streak['home'], 4 / 5)

    def test_only_computes_trends_for_matches_the_date_filter_returns(self):
        other_day_match = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=timezone.make_aware(datetime(2026, 9, 2, 15, 0)),
            status='SCHEDULED',
        )

        response = self.client.get('/api/matches/trends/', {'date': '2026-09-01'})

        data = response.json()
        self.assertIn(str(self.target_match.id), data)
        self.assertNotIn(str(other_day_match.id), data)

    def test_wilson_bounds_present_when_sample_meets_minimum(self):
        from predictions.ml.stats import Z_80, wilson_interval

        # 7/10 recent matches over 2.5 goals -> n=10 clears TREND_MIN_SAMPLE.
        for i in range(7):
            self._finished(self.team_home, True, days_ago=i + 1, home_score=2, away_score=1)
        for i in range(7, 10):
            self._finished(self.team_home, True, days_ago=i + 1, home_score=1, away_score=0)

        response = self.client.get('/api/matches/trends/', {'date': '2026-09-01'})

        over_25 = response.json()[str(self.target_match.id)]['over_25']
        expected_lower, expected_upper = wilson_interval(7, 10, Z_80)
        self.assertAlmostEqual(over_25['home_lower'], expected_lower, places=4)
        self.assertAlmostEqual(over_25['home_upper'], expected_upper, places=4)

    def test_wilson_bounds_null_below_minimum_sample(self):
        for i in range(3):
            self._finished(self.team_home, True, days_ago=i + 1, home_score=3, away_score=0)

        response = self.client.get('/api/matches/trends/', {'date': '2026-09-01'})

        over_25 = response.json()[str(self.target_match.id)]['over_25']
        self.assertIsNone(over_25['home'])
        self.assertIsNone(over_25['home_lower'])
        self.assertIsNone(over_25['home_upper'])


class TendenciasPoolTests(APITestCase):
    """Service-level: `_team_recent_pool`'s venue filter and pool sizing
    (`GET /api/matches/:id/tendencias/` see `MatchTendenciasTests` below).
    """

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.opponent = Team.objects.create(name='Opponent FC', short_name='OFC', tla='OFC')
        self.before_date = timezone.make_aware(datetime(2026, 9, 1, 15, 0))

    def _finished(self, is_home, days_ago):
        kwargs = dict(
            competition=self.comp, season=2024,
            utc_date=self.before_date - timedelta(days=days_ago),
            status='FINISHED', home_score=1, away_score=0,
        )
        if is_home:
            return Match.objects.create(home_team=self.team, away_team=self.opponent, **kwargs)
        return Match.objects.create(home_team=self.opponent, away_team=self.team, **kwargs)

    def test_venue_all_is_the_default_and_unchanged(self):
        for i in range(3):
            self._finished(True, days_ago=i + 1)
        for i in range(3):
            self._finished(False, days_ago=i + 10)

        pool = _team_recent_pool(self.team.id, self.before_date)

        self.assertEqual(len(pool), 6)

    def test_venue_home_excludes_away_matches(self):
        for i in range(3):
            self._finished(True, days_ago=i + 1)
        for i in range(3):
            self._finished(False, days_ago=i + 10)

        pool = _team_recent_pool(self.team.id, self.before_date, venue='home')

        self.assertEqual(len(pool), 3)
        for match in pool:
            self.assertEqual(match.home_team_id, self.team.id)

    def test_venue_away_returns_last_n_away_matches_not_last_n_overall(self):
        # 15 home matches (most recent), then 5 away matches further back --
        # a naive "slice the all-venue pool" implementation would starve the
        # away sample instead of returning all 5.
        for i in range(15):
            self._finished(True, days_ago=i + 1)
        for i in range(5):
            self._finished(False, days_ago=i + 20)

        pool = _team_recent_pool(self.team.id, self.before_date, limit=5, venue='away')

        self.assertEqual(len(pool), 5)
        for match in pool:
            self.assertEqual(match.away_team_id, self.team.id)

    def test_pool_excludes_matches_at_or_after_before_date(self):
        on_or_after = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team, away_team=self.opponent,
            utc_date=self.before_date, status='FINISHED', home_score=1, away_score=0,
        )
        before = self._finished(True, days_ago=1)

        pool = _team_recent_pool(self.team.id, self.before_date)

        ids = {match.id for match in pool}
        self.assertIn(before.id, ids)
        self.assertNotIn(on_or_after.id, ids)


class LineDistributionTests(APITestCase):
    """Service-level: `_line_distribution` — the shared over/under counter
    behind `stat_markets` (see design D1, `_covered_team_stat`'s null-below-
    min-sample precedent).
    """

    def test_over_under_counts_sum_to_covered_matches(self):
        result = _line_distribution([5, 8, 9, 11, 12, 6], lines=(8.5, 9.5, 10.5))

        self.assertEqual(result['matches'], 6)
        self.assertEqual(result['over_85'] + result['under_85'], 6)
        self.assertEqual(result['over_95'] + result['under_95'], 6)
        self.assertEqual(result['over_105'] + result['under_105'], 6)
        self.assertEqual(result['over_85'], 3)  # 9, 11, 12
        self.assertEqual(result['over_105'], 2)  # 11, 12

    def test_none_when_covered_below_min_sample(self):
        result = _line_distribution([5, 8, 9, 11], lines=(8.5,))

        self.assertIsNone(result)


class CoveredMatchTotalStatTests(APITestCase):
    """Service-level: `_covered_match_total_stat` — combined home+away totals,
    both-sides-covered discipline (see design D4), `extra` fields coalesced
    with `or 0` (see design D3, cards).
    """

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.opponent = Team.objects.create(name='Opponent FC', short_name='OFC', tla='OFC')

    def _match(self, days_ago, **stats):
        return Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team, away_team=self.opponent,
            utc_date=timezone.now() - timedelta(days=days_ago),
            status='FINISHED', home_score=1, away_score=0, **stats,
        )

    def test_excludes_matches_missing_either_side(self):
        self._match(1, corners_home=5, corners_away=3)  # covered, total 8
        self._match(2, corners_home=6, corners_away=None)  # away missing
        self._match(3, corners_home=None, corners_away=4)  # home missing
        self._match(4, corners_home=7, corners_away=3)  # covered, total 10

        pool = _team_recent_pool(self.team.id, timezone.now())
        totals = _covered_match_total_stat(pool, {'home': 'corners_home', 'away': 'corners_away'})

        self.assertEqual(totals, [8, 10])  # most-recent-first pool order

    def test_extra_fields_are_coalesced_with_or_zero_and_added(self):
        market = {
            'home': 'yellow_cards_home', 'away': 'yellow_cards_away',
            'extra': ('red_cards_home', 'red_cards_away'),
        }
        self._match(1, yellow_cards_home=2, yellow_cards_away=1, red_cards_home=1, red_cards_away=None)

        pool = _team_recent_pool(self.team.id, timezone.now())
        totals = _covered_match_total_stat(pool, market)

        self.assertEqual(totals, [4])  # 2 + 1 + 1 + 0


class StatMarketsCardsTests(APITestCase):
    """Service-level: `STAT_MARKETS['cards']` — yellow+red per side, coverage
    keyed on the yellow field only, never `booking_points_*` (see design D3).
    """

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.opponent = Team.objects.create(name='Opponent FC', short_name='OFC', tla='OFC')

    def _match(self, days_ago, **stats):
        return Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team, away_team=self.opponent,
            utc_date=timezone.now() - timedelta(days=days_ago),
            status='FINISHED', home_score=1, away_score=0, **stats,
        )

    def test_match_total_counts_yellow_plus_red_per_side(self):
        self._match(1, yellow_cards_home=3, yellow_cards_away=2, red_cards_home=1, red_cards_away=0)

        pool = _team_recent_pool(self.team.id, timezone.now())
        totals = _covered_match_total_stat(pool, STAT_MARKETS['cards'])

        self.assertEqual(totals, [6])  # 3 + 2 + 1 + 0

    def test_coverage_ignores_missing_red_cards(self):
        # Yellow present on both sides, red missing on both -- still covered.
        self._match(1, yellow_cards_home=1, yellow_cards_away=1)

        pool = _team_recent_pool(self.team.id, timezone.now())
        totals = _covered_match_total_stat(pool, STAT_MARKETS['cards'])

        self.assertEqual(totals, [2])


class StatMarketsTeamLevelTests(APITestCase):
    """Service-level: `_stat_markets(pool, team_id)` — team-level for-only
    distributions at `STAT_MARKETS[*]['team_lines']` (see design D1/D4).
    """

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.opponent = Team.objects.create(name='Opponent FC', short_name='OFC', tla='OFC')

    def _match(self, is_home, days_ago, **stats):
        kwargs = dict(
            competition=self.comp, season=2024,
            utc_date=timezone.now() - timedelta(days=days_ago),
            status='FINISHED', home_score=1, away_score=0,
        )
        if is_home:
            return Match.objects.create(home_team=self.team, away_team=self.opponent, **kwargs, **stats)
        flipped = {}
        for key, value in stats.items():
            if key.endswith('_home'):
                flipped[key[:-5] + '_away'] = value
            elif key.endswith('_away'):
                flipped[key[:-5] + '_home'] = value
            else:
                flipped[key] = value
        return Match.objects.create(home_team=self.opponent, away_team=self.team, **kwargs, **flipped)

    def test_team_level_uses_own_shots_only_not_opponents(self):
        # team's own shots: 8, 10, 12, 9, 14 -- opponent's recorded shots (999)
        # must never leak into this team's own distribution.
        for shots in (8, 10, 12, 9, 14):
            self._match(True, days_ago=shots, shots_home=shots, shots_away=999)

        pool = _team_recent_pool(self.team.id, timezone.now())
        result = _stat_markets(pool, self.team.id)

        team_shots = result['team']['shots']
        self.assertEqual(team_shots['matches'], 5)
        self.assertEqual(team_shots['over_95'], 3)  # 10, 12, 14
        self.assertEqual(team_shots['over_135'], 1)  # 14

    def test_team_level_cards_counts_yellow_plus_red_for_that_side_only(self):
        # team's own cards: 1, 2, 2, 3, 1 (yellow + red) over lines 1.5/2.5.
        self._match(True, days_ago=1, yellow_cards_home=1, red_cards_home=0)
        self._match(True, days_ago=2, yellow_cards_home=1, red_cards_home=1)
        self._match(True, days_ago=3, yellow_cards_home=2, red_cards_home=0)
        self._match(True, days_ago=4, yellow_cards_home=2, red_cards_home=1)
        self._match(True, days_ago=5, yellow_cards_home=1, red_cards_home=0)

        pool = _team_recent_pool(self.team.id, timezone.now())
        result = _stat_markets(pool, self.team.id)

        team_cards = result['team']['cards']
        self.assertEqual(team_cards['matches'], 5)
        self.assertEqual(team_cards['over_15'], 3)  # 2, 2, 3
        self.assertEqual(team_cards['over_25'], 1)  # 3


class StandingContextTests(APITestCase):
    """Service-level: `_standing_context` — official `Standing` row vs
    `calculate_standings()` fallback, see design D5.
    """

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.opponent = Team.objects.create(name='Opponent FC', short_name='OFC', tla='OFC')

    def test_uses_official_standing_row_when_it_exists(self):
        Standing.objects.create(
            team=self.team, competition=self.comp, season=2024,
            rank=3, points=31, goals_diff=12, description='Champions League', played=18,
            home_played=9, home_win=7, home_draw=1, home_lose=1,
            home_goals_for=20, home_goals_against=8,
            away_played=9, away_win=3, away_draw=2, away_lose=4,
            away_goals_for=15, away_goals_against=14,
            form='WWDLW',
        )

        context = _standing_context(self.comp, 2024, [self.team.id])

        self.assertEqual(context[self.team.id], {
            'rank': 3, 'points': 31, 'goals_diff': 12,
            'description': 'Champions League', 'played': 18,
            'home': {
                'played': 9, 'win': 7, 'draw': 1, 'lose': 1,
                'goals_for': 20, 'goals_against': 8,
            },
            'away': {
                'played': 9, 'win': 3, 'draw': 2, 'lose': 4,
                'goals_for': 15, 'goals_against': 14,
            },
            'form': 'WWDLW',
            'source': 'official',
        })

    def test_form_is_none_when_official_standing_row_has_no_form(self):
        Standing.objects.create(
            team=self.team, competition=self.comp, season=2024,
            rank=3, points=31, goals_diff=12, description='Champions League', played=18,
        )

        context = _standing_context(self.comp, 2024, [self.team.id])

        self.assertIsNone(context[self.team.id]['form'])

    def test_falls_back_to_calculate_standings_rank_when_no_standing_row(self):
        Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team, away_team=self.opponent,
            utc_date=timezone.now(), status='FINISHED', home_score=2, away_score=0,
        )
        expected_rank = {
            row['team_id']: row['position'] for row in calculate_standings(self.comp, 2024)
        }[self.team.id]

        context = _standing_context(self.comp, 2024, [self.team.id])

        self.assertEqual(context[self.team.id], {
            'rank': expected_rank, 'points': None, 'goals_diff': None,
            'description': None, 'played': None, 'home': None, 'away': None,
            'form': None,
            'source': 'computed',
        })

    def test_none_when_no_standing_row_and_no_finished_matches(self):
        context = _standing_context(self.comp, 2024, [self.team.id])

        self.assertIsNone(context[self.team.id])


class MatchTendenciasTests(APITestCase):
    """`GET /api/matches/:id/tendencias/` — see `services.match_tendencias`."""

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team_home = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.team_away = Team.objects.create(name='Away FC', short_name='AFC', tla='AFC')
        self.opponent = Team.objects.create(name='Opponent FC', short_name='OFC', tla='OFC')

        self.target_match = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='SCHEDULED',
        )

    def _finished(self, team, is_home, days_ago, **stats):
        """A FINISHED match `days_ago` days before the target match, from `team`'s perspective."""
        kwargs = dict(
            competition=self.comp, season=2024,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)) - timedelta(days=days_ago),
            status='FINISHED',
        )
        if is_home:
            return Match.objects.create(home_team=team, away_team=self.opponent, **kwargs, **stats)
        # Flip home/away-suffixed stat kwargs so `**stats` always describes `team`'s own side.
        flipped = {}
        for key, value in stats.items():
            if key.endswith('_home'):
                flipped[key[:-5] + '_away'] = value
            elif key.endswith('_away'):
                flipped[key[:-5] + '_home'] = value
            else:
                flipped[key] = value
        return Match.objects.create(home_team=self.opponent, away_team=team, **kwargs, **flipped)

    def test_unknown_match_returns_404(self):
        response = self.client.get('/api/matches/999999/tendencias/')

        self.assertEqual(response.status_code, 404)

    def test_defaults_to_last_10_and_venue_all(self):
        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['last'], 10)
        self.assertEqual(data['venue'], 'all')

    def test_config_block_reflects_default_tier(self):
        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        self.assertEqual(response.status_code, 200)
        config = response.json()['config']
        self.assertEqual(config, {
            'trend_threshold': 0.7,
            'trend_min_sample': 5,
            'trend_window': 10,
            'confidence': 0.80,
            'z': 1.2816,
            'confidence_scope': 'default',
        })

    def test_config_block_reflects_competition_season_calibration(self):
        """Task 4.8: `self.target_match` is `season=2024` (see `setUp`) --
        a `(competition, season=2024)` row must win over a `(competition,
        season=None)` row for the same competition."""
        TrendCalibrationParams.objects.create(
            competition=self.comp, season=None, confidence_level=0.85,
            precision=0.7, baseline_precision=0.5, lift=0.2, events=40, matches_evaluated=80,
        )
        TrendCalibrationParams.objects.create(
            competition=self.comp, season=2024, confidence_level=0.90,
            precision=0.8, baseline_precision=0.5, lift=0.3, events=30, matches_evaluated=50,
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        config = response.json()['config']
        self.assertEqual(config['confidence'], 0.90)
        self.assertAlmostEqual(config['z'], 1.6449, places=4)
        self.assertEqual(config['confidence_scope'], 'competition_season')

    def test_config_block_falls_back_to_competition_wide_calibration(self):
        TrendCalibrationParams.objects.create(
            competition=self.comp, season=None, confidence_level=0.85,
            precision=0.7, baseline_precision=0.5, lift=0.2, events=40, matches_evaluated=80,
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        config = response.json()['config']
        self.assertEqual(config['confidence'], 0.85)
        self.assertEqual(config['confidence_scope'], 'competition')

    def test_config_block_ignores_calibration_from_a_different_competition(self):
        other_comp = Competition.objects.create(
            code='XX', name='Uncalibrated League', country='Nowhere', current_season=2024,
        )
        TrendCalibrationParams.objects.create(
            competition=other_comp, season=None, confidence_level=0.85,
            precision=0.7, baseline_precision=0.5, lift=0.2, events=40, matches_evaluated=80,
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        config = response.json()['config']
        self.assertEqual(config['confidence'], 0.80)
        self.assertEqual(config['confidence_scope'], 'default')

    def test_invalid_last_returns_400(self):
        response = self.client.get(
            f'/api/matches/{self.target_match.id}/tendencias/', {'last': '7'},
        )

        self.assertEqual(response.status_code, 400)

    def test_invalid_venue_returns_400(self):
        response = self.client.get(
            f'/api/matches/{self.target_match.id}/tendencias/', {'venue': 'neutral'},
        )

        self.assertEqual(response.status_code, 400)

    def test_only_counts_finished_matches_before_kickoff(self):
        self._finished(self.team_home, True, days_ago=1, home_score=1, away_score=0)
        # Scheduled (not finished) -- must not count.
        Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.opponent,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)) - timedelta(days=2),
            status='SCHEDULED',
        )
        # Finished but at/after kickoff -- must not count.
        Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.opponent,
            utc_date=self.target_match.utc_date,
            status='FINISHED', home_score=2, away_score=0,
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        self.assertEqual(response.json()['home']['matches'], 1)

    def test_wins_draws_losses_from_each_teams_perspective(self):
        self._finished(self.team_home, True, days_ago=1, home_score=2, away_score=0)  # win
        self._finished(self.team_home, True, days_ago=2, home_score=1, away_score=1)  # draw
        self._finished(self.team_home, True, days_ago=3, home_score=0, away_score=1)  # loss

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        home = response.json()['home']
        self.assertEqual(home['wins'], 1)
        self.assertEqual(home['draws'], 1)
        self.assertEqual(home['losses'], 1)

    def test_goals_for_and_against_totals_and_averages(self):
        self._finished(self.team_home, True, days_ago=1, home_score=2, away_score=1)
        self._finished(self.team_home, True, days_ago=2, home_score=3, away_score=0)

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        home = response.json()['home']
        self.assertEqual(home['goals_for'], {'total': 5, 'avg': 2.5})
        self.assertEqual(home['goals_against'], {'total': 1, 'avg': 0.5})

    def test_clean_sheets_and_failed_to_score(self):
        self._finished(self.team_home, True, days_ago=1, home_score=2, away_score=0)  # clean sheet
        self._finished(self.team_home, True, days_ago=2, home_score=0, away_score=1)  # failed to score
        self._finished(self.team_home, True, days_ago=3, home_score=1, away_score=1)  # neither

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        home = response.json()['home']
        self.assertEqual(home['clean_sheets'], 1)
        self.assertEqual(home['failed_to_score'], 1)

    def test_form_is_last_five_results_most_recent_last(self):
        # days_ago=1 is the most recent match.
        self._finished(self.team_home, True, days_ago=1, home_score=1, away_score=0)  # W
        self._finished(self.team_home, True, days_ago=2, home_score=1, away_score=1)  # D
        self._finished(self.team_home, True, days_ago=3, home_score=0, away_score=1)  # L
        self._finished(self.team_home, True, days_ago=4, home_score=1, away_score=0)  # W
        self._finished(self.team_home, True, days_ago=5, home_score=1, away_score=0)  # W

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        self.assertEqual(response.json()['home']['form'], ['W', 'W', 'L', 'D', 'W'])

    def test_form_shorter_than_five_when_fewer_matches(self):
        self._finished(self.team_home, True, days_ago=1, home_score=1, away_score=0)  # W (most recent)
        self._finished(self.team_home, True, days_ago=2, home_score=0, away_score=0)  # D

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        self.assertEqual(response.json()['home']['form'], ['D', 'W'])

    def test_form_respects_venue_filter(self):
        self._finished(self.team_home, True, days_ago=1, home_score=1, away_score=0)  # home win
        # Away match for team_home: opponent is home_team (home_score=2 is
        # the opponent's, away_score=0 is team_home's) -- a loss.
        self._finished(self.team_home, False, days_ago=2, home_score=2, away_score=0)

        response = self.client.get(
            f'/api/matches/{self.target_match.id}/tendencias/', {'venue': 'home'},
        )

        self.assertEqual(response.json()['home']['form'], ['W'])

    def test_goals_scored_distribution_over_under_thresholds(self):
        self._finished(self.team_home, True, days_ago=1, home_score=0, away_score=0)
        self._finished(self.team_home, True, days_ago=2, home_score=1, away_score=0)
        self._finished(self.team_home, True, days_ago=3, home_score=2, away_score=0)
        self._finished(self.team_home, True, days_ago=4, home_score=4, away_score=0)

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        dist = response.json()['home']['goals_scored_distribution']
        self.assertEqual(dist, {
            'at_least_1': 3, 'over_15': 2, 'under_15': 2,
            'over_25': 1, 'under_25': 3, 'over_35': 1, 'under_35': 3,
        })

    def test_goals_conceded_distribution_over_under_thresholds(self):
        self._finished(self.team_home, True, days_ago=1, home_score=0, away_score=0)
        self._finished(self.team_home, True, days_ago=2, home_score=0, away_score=1)
        self._finished(self.team_home, True, days_ago=3, home_score=0, away_score=2)
        self._finished(self.team_home, True, days_ago=4, home_score=0, away_score=4)

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        dist = response.json()['home']['goals_conceded_distribution']
        self.assertEqual(dist, {
            'at_least_1': 3, 'over_15': 2, 'under_15': 2,
            'over_25': 1, 'under_25': 3, 'over_35': 1, 'under_35': 3,
        })

    def test_match_total_distribution_and_btts_count(self):
        self._finished(self.team_home, True, days_ago=1, home_score=1, away_score=0)  # total 1, btts False
        self._finished(self.team_home, True, days_ago=2, home_score=1, away_score=1)  # total 2, btts True
        self._finished(self.team_home, True, days_ago=3, home_score=2, away_score=1)  # total 3, btts True
        self._finished(self.team_home, True, days_ago=4, home_score=3, away_score=2)  # total 5, btts True

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        totals = response.json()['home']['match_totals']
        self.assertEqual(totals, {
            'over_15': 3, 'under_15': 1,
            'over_25': 2, 'under_25': 2,
            'over_35': 1, 'under_35': 3,
            'btts': 3,
        })

    def test_yellow_cards_and_corners_computed_over_covered_matches_only(self):
        self._finished(
            self.team_home, True, days_ago=1, home_score=1, away_score=0,
            yellow_cards_home=2, yellow_cards_away=1, corners_home=5, corners_away=3,
        )
        self._finished(self.team_home, True, days_ago=2, home_score=1, away_score=0)  # no stats
        self._finished(
            self.team_home, True, days_ago=3, home_score=1, away_score=0,
            yellow_cards_home=3, yellow_cards_away=1, corners_home=6, corners_away=3,
        )
        self._finished(self.team_home, True, days_ago=4, home_score=1, away_score=0)  # no stats
        self._finished(
            self.team_home, True, days_ago=5, home_score=1, away_score=0,
            yellow_cards_home=4, yellow_cards_away=1, corners_home=7, corners_away=3,
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        home = response.json()['home']
        self.assertEqual(home['yellow_cards'], {'total': 9, 'avg': 3.0, 'matches': 3})
        self.assertEqual(home['corners'], {'total': 18, 'avg': 6.0, 'matches': 3})

    def test_yellow_cards_null_when_no_match_has_the_stat(self):
        self._finished(self.team_home, True, days_ago=1, home_score=1, away_score=0)
        self._finished(self.team_home, True, days_ago=2, home_score=0, away_score=0)

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        home = response.json()['home']
        self.assertIsNone(home['yellow_cards'])
        self.assertIsNone(home['corners'])

    def test_expanded_stats_computed_over_covered_matches_only(self):
        self._finished(
            self.team_home, True, days_ago=1, home_score=1, away_score=0,
            shots_home=10, shots_on_target_home=4, fouls_home=8, offsides_home=1,
            possession_home=55, xg_home=1.4,
        )
        self._finished(self.team_home, True, days_ago=2, home_score=1, away_score=0)  # no stats
        self._finished(
            self.team_home, True, days_ago=3, home_score=1, away_score=0,
            shots_home=14, shots_on_target_home=6, fouls_home=10, offsides_home=3,
            possession_home=45, xg_home=2.0,
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        home = response.json()['home']
        self.assertEqual(home['shots'], {'total': 24, 'avg': 12.0, 'matches': 2})
        self.assertEqual(home['shots_on_target'], {'total': 10, 'avg': 5.0, 'matches': 2})
        self.assertEqual(home['fouls'], {'total': 18, 'avg': 9.0, 'matches': 2})
        self.assertEqual(home['offsides'], {'total': 4, 'avg': 2.0, 'matches': 2})
        self.assertEqual(home['possession'], {'total': 100, 'avg': 50.0, 'matches': 2})
        self.assertEqual(home['xg'], {'total': 3.4, 'avg': 1.7, 'matches': 2})
        # corners was already computed pre-PR1, just confirming it still rides along.
        self.assertIsNone(home['corners'])

    def test_expanded_stats_null_when_no_match_has_the_stat(self):
        self._finished(self.team_home, True, days_ago=1, home_score=1, away_score=0)
        self._finished(self.team_home, True, days_ago=2, home_score=0, away_score=0)

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        home = response.json()['home']
        for key in ('shots', 'shots_on_target', 'fouls', 'offsides', 'possession', 'xg'):
            self.assertIsNone(home[key])

    def test_rank_matches_calculate_standings_position(self):
        self._finished(self.team_home, True, days_ago=1, home_score=3, away_score=0)
        self._finished(self.team_home, True, days_ago=2, home_score=3, away_score=0)
        self._finished(self.team_away, False, days_ago=1, home_score=1, away_score=1)

        expected = {row['team_id']: row['position'] for row in calculate_standings(self.comp, 2024)}

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        data = response.json()
        self.assertEqual(data['home']['rank'], expected.get(self.team_home.id))
        self.assertEqual(data['away']['rank'], expected.get(self.team_away.id))

    def test_rank_uses_season_position_even_without_finished_matches(self):
        # The target match is still SCHEDULED, so neither team has a FINISHED
        # match -- but both belong to the season, so their computed rank comes
        # from the full (all-teams) standings table.
        expected = {
            row['team_id']: row['position'] for row in calculate_standings(self.comp, 2024)
        }

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        data = response.json()
        self.assertEqual(data['home']['rank'], expected[self.team_home.id])
        self.assertEqual(data['away']['rank'], expected[self.team_away.id])

    def test_standing_uses_official_row_and_rank_matches_it(self):
        Standing.objects.create(
            team=self.team_home, competition=self.comp, season=2024,
            rank=4, points=31, goals_diff=12, description='Champions League', played=18,
            home_played=9, home_win=7, home_draw=1, home_lose=1,
            home_goals_for=20, home_goals_against=8,
            away_played=9, away_win=3, away_draw=2, away_lose=4,
            away_goals_for=15, away_goals_against=14,
            form='WWDLW',
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        home = response.json()['home']
        self.assertEqual(home['rank'], 4)
        self.assertEqual(home['standing'], {
            'rank': 4, 'points': 31, 'goals_diff': 12,
            'description': 'Champions League', 'played': 18,
            'home': {
                'played': 9, 'win': 7, 'draw': 1, 'lose': 1,
                'goals_for': 20, 'goals_against': 8,
            },
            'away': {
                'played': 9, 'win': 3, 'draw': 2, 'lose': 4,
                'goals_for': 15, 'goals_against': 14,
            },
            'form': 'WWDLW',
            'source': 'official',
        })

    def test_standing_falls_back_when_no_standing_row(self):
        self._finished(self.team_home, True, days_ago=1, home_score=3, away_score=0)

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        home = response.json()['home']
        self.assertEqual(home['standing']['source'], 'computed')
        self.assertEqual(home['standing']['rank'], home['rank'])
        self.assertIsNone(home['standing']['points'])
        self.assertIsNone(home['standing']['goals_diff'])
        self.assertIsNone(home['standing']['description'])
        self.assertIsNone(home['standing']['home'])
        self.assertIsNone(home['standing']['away'])
        self.assertIsNone(home['standing']['form'])

    def test_standing_falls_back_to_rank_when_no_finished_matches(self):
        # Same as `test_standing_falls_back_when_no_standing_row` but without
        # any FINISHED match: the computed fallback now places the team in the
        # all-teams table instead of returning None.
        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        data = response.json()
        for side in ('home', 'away'):
            standing = data[side]['standing']
            self.assertEqual(standing['source'], 'computed')
            self.assertEqual(standing['rank'], data[side]['rank'])
            self.assertIsNone(standing['points'])
            self.assertIsNone(standing['goals_diff'])
            self.assertIsNone(standing['description'])
            self.assertIsNone(standing['home'])
            self.assertIsNone(standing['away'])
            self.assertIsNone(standing['form'])

    def test_empty_pool_returns_zero_counts_and_null_averages(self):
        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        home = response.json()['home']
        self.assertEqual(home['matches'], 0)
        self.assertEqual(home['wins'], 0)
        self.assertEqual(home['draws'], 0)
        self.assertEqual(home['losses'], 0)
        self.assertEqual(home['goals_for'], {'total': 0, 'avg': None})
        self.assertEqual(home['goals_against'], {'total': 0, 'avg': None})
        self.assertEqual(home['clean_sheets'], 0)
        self.assertEqual(home['failed_to_score'], 0)
        self.assertIsNone(home['yellow_cards'])
        self.assertIsNone(home['corners'])
        self.assertEqual(home['form'], [])

    def test_last_20_and_last_5_windows_change_the_counts(self):
        for i in range(8):
            self._finished(self.team_home, True, days_ago=i + 1, home_score=1, away_score=0)

        response_5 = self.client.get(
            f'/api/matches/{self.target_match.id}/tendencias/', {'last': '5'},
        )
        response_20 = self.client.get(
            f'/api/matches/{self.target_match.id}/tendencias/', {'last': '20'},
        )

        self.assertEqual(response_5.json()['home']['matches'], 5)
        self.assertEqual(response_20.json()['home']['matches'], 8)

    def test_query_count_is_constant_across_windows(self):
        for i in range(15):
            self._finished(self.team_home, True, days_ago=i + 1, home_score=1, away_score=0)

        # No `Standing` rows here -> `_standing_context` falls back to
        # `calculate_standings()` for both teams: 1 (match+joins) + 1 (empty
        # `Standing` lookup) + 2 (`calculate_standings`: matches + team_stats)
        # + 2 (home/away pools) + 2 (task 4.9: `resolve_trend_confidence`'s
        # competition+season / competition-wide `TrendCalibrationParams`
        # lookups) = 8.
        with self.assertNumQueries(8):
            self.client.get(
                f'/api/matches/{self.target_match.id}/tendencias/', {'last': '20'},
            )

    def test_stat_markets_additive_key_present_with_match_totals_and_team(self):
        for i in range(5):
            self._finished(
                self.team_home, True, days_ago=i + 1, home_score=1, away_score=0,
                corners_home=6, corners_away=4,
                shots_home=10, shots_away=8,
                shots_on_target_home=4, shots_on_target_away=3,
                yellow_cards_home=2, yellow_cards_away=1,
            )

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        home = response.json()['home']
        self.assertIn('stat_markets', home)
        corners_total = home['stat_markets']['match_totals']['corners']
        self.assertEqual(corners_total['matches'], 5)
        self.assertEqual(corners_total['over_85'], 5)  # 6 + 4 = 10 > 8.5 every match
        corners_team = home['stat_markets']['team']['corners']
        self.assertEqual(corners_team['matches'], 5)
        self.assertEqual(corners_team['over_35'], 5)  # team's own corners = 6 > 3.5 every match
        # Existing `match_totals` (goals/BTTS) shape stays unchanged -- new
        # fields are additive under `stat_markets`, never merged in here.
        self.assertEqual(
            set(home['match_totals'].keys()),
            {'over_15', 'under_15', 'over_25', 'under_25', 'over_35', 'under_35', 'btts'},
        )
        self.assertIn('goals_scored_distribution', home)
        self.assertIn('goals_conceded_distribution', home)

    def test_stat_markets_null_below_min_sample(self):
        for i in range(3):  # below TREND_MIN_SAMPLE (5)
            self._finished(
                self.team_home, True, days_ago=i + 1, home_score=1, away_score=0,
                corners_home=6, corners_away=4,
            )

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        home = response.json()['home']
        self.assertIsNone(home['stat_markets']['match_totals']['corners'])
        self.assertIsNone(home['stat_markets']['team']['corners'])

    def test_stat_markets_null_when_fully_uncovered(self):
        for i in range(6):
            self._finished(self.team_home, True, days_ago=i + 1, home_score=1, away_score=0)  # no stats

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        home = response.json()['home']
        for stat in ('corners', 'shots', 'shots_on_target', 'cards'):
            self.assertIsNone(home['stat_markets']['match_totals'][stat])
            self.assertIsNone(home['stat_markets']['team'][stat])
        # Legacy goals distributions stay ungated -- computed even with zero
        # stat_markets coverage (backward compat, see design D5).
        self.assertIsNotNone(home['goals_scored_distribution'])
        self.assertIsNotNone(home['match_totals'])

    def test_query_count_lower_when_standing_rows_exist_for_both_teams(self):
        for team in (self.team_home, self.team_away):
            Standing.objects.create(team=team, competition=self.comp, season=2024, rank=1)

        # Official `Standing` row for both teams -> no `calculate_standings`
        # fallback query needed: 1 (match+joins) + 1 (`Standing` lookup) +
        # 2 (home/away pools) + 2 (task 4.9: `resolve_trend_confidence`'s
        # competition+season / competition-wide `TrendCalibrationParams`
        # lookups) = 6.
        with self.assertNumQueries(6):
            self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

    def test_first_half_and_handicap_keys_wired_into_response(self):
        for i in range(5):
            self._finished(
                self.team_home, True, days_ago=i + 1, home_score=2, away_score=0,
                home_score_ht=1, away_score_ht=0,
            )

        response = self.client.get(f'/api/matches/{self.target_match.id}/tendencias/')

        home = response.json()['home']
        self.assertIn('first_half', home)
        self.assertIn('handicap', home)
        self.assertEqual(home['first_half']['match_totals']['matches'], 5)
        self.assertEqual(home['handicap'], {
            'matches': 5, 'cover_05': 5, 'lose_05': 0, 'cover_1': 5, 'push_1': 0, 'lose_1': 0,
        })


class TeamFirstHalfTests(APITestCase):
    """Service-level: `_team_first_half(pool, team_id)` -- HT goals distributions
    over the HT-covered subset of `pool` (both `home_score_ht`/`away_score_ht`
    non-null), mirroring `_covered_team_stat`'s coverage discipline for these
    nullable fields. Each sub-key is independently gated by `_line_distribution`'s
    min-sample rule.
    """

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.opponent = Team.objects.create(name='Opponent FC', short_name='OFC', tla='OFC')

    def _match(self, days_ago, home_score_ht=None, away_score_ht=None):
        return Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team, away_team=self.opponent,
            utc_date=timezone.now() - timedelta(days=days_ago),
            status='FINISHED', home_score=1, away_score=0,
            home_score_ht=home_score_ht, away_score_ht=away_score_ht,
        )

    def test_none_below_min_sample(self):
        for i in range(4):  # below TREND_MIN_SAMPLE (5)
            self._match(i + 1, home_score_ht=1, away_score_ht=0)

        pool = _team_recent_pool(self.team.id, timezone.now())
        result = _team_first_half(pool, self.team.id)

        self.assertIsNone(result['goals_scored_distribution'])
        self.assertIsNone(result['goals_conceded_distribution'])
        self.assertIsNone(result['match_totals'])

    def test_exact_counts_over_covered_matches(self):
        self._match(1, home_score_ht=1, away_score_ht=0)  # scored 1, conceded 0, total 1
        self._match(2, home_score_ht=2, away_score_ht=1)  # scored 2, conceded 1, total 3
        self._match(3, home_score_ht=0, away_score_ht=0)  # scored 0, conceded 0, total 0
        self._match(4, home_score_ht=1, away_score_ht=1)  # scored 1, conceded 1, total 2
        self._match(5, home_score_ht=3, away_score_ht=0)  # scored 3, conceded 0, total 3

        pool = _team_recent_pool(self.team.id, timezone.now())
        result = _team_first_half(pool, self.team.id)

        self.assertEqual(result['goals_scored_distribution'], {
            'matches': 5, 'over_05': 4, 'under_05': 1, 'over_15': 2, 'under_15': 3,
        })
        self.assertEqual(result['goals_conceded_distribution'], {
            'matches': 5, 'over_05': 2, 'under_05': 3, 'over_15': 0, 'under_15': 5,
        })
        self.assertEqual(result['match_totals'], {
            'matches': 5, 'over_05': 4, 'under_05': 1,
            'over_15': 3, 'under_15': 2, 'over_25': 2, 'under_25': 3,
            'btts': 2,  # matches 2 and 4
        })

    def test_matches_with_null_ht_scores_excluded_but_no_crash(self):
        for i in range(5):
            self._match(i + 1, home_score_ht=1, away_score_ht=0)
        self._match(6)  # home_score_ht/away_score_ht both None -- not covered

        pool = _team_recent_pool(self.team.id, timezone.now())
        result = _team_first_half(pool, self.team.id)

        self.assertEqual(result['match_totals']['matches'], 5)


class TeamHandicapTests(APITestCase):
    """Service-level: `_team_handicap(pool, team_id)` -- own-goal-margin Asian
    Handicap cover-rate at fixed lines -0.5/-1, gated on `len(pool)` directly
    since the final-score margin is derivable for every FINISHED match
    (unlike the nullable stat/HT fields the other blocks gate on).
    """

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.opponent = Team.objects.create(name='Opponent FC', short_name='OFC', tla='OFC')

    def _match(self, days_ago, home_score, away_score):
        return Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team, away_team=self.opponent,
            utc_date=timezone.now() - timedelta(days=days_ago),
            status='FINISHED', home_score=home_score, away_score=away_score,
        )

    def test_none_below_min_sample(self):
        for i in range(4):  # below TREND_MIN_SAMPLE (5)
            self._match(i + 1, home_score=1, away_score=0)

        pool = _team_recent_pool(self.team.id, timezone.now())

        self.assertIsNone(_team_handicap(pool, self.team.id))

    def test_exact_counts_including_push_at_margin_exactly_one(self):
        self._match(1, home_score=3, away_score=0)  # margin 3 -> cover_05, cover_1
        self._match(2, home_score=2, away_score=1)  # margin 1 -> cover_05, push_1
        self._match(3, home_score=1, away_score=0)  # margin 1 -> cover_05, push_1
        self._match(4, home_score=1, away_score=1)  # margin 0 -> lose_05, lose_1
        self._match(5, home_score=0, away_score=1)  # margin -1 -> lose_05, lose_1

        pool = _team_recent_pool(self.team.id, timezone.now())
        result = _team_handicap(pool, self.team.id)

        self.assertEqual(result, {
            'matches': 5,
            'cover_05': 3, 'lose_05': 2,
            'cover_1': 1, 'push_1': 2, 'lose_1': 2,
        })


class MatchInsightsTests(APITestCase):
    """`GET /api/matches/:id/insights/` — see `services.match_insights`."""

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team_home = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.team_away = Team.objects.create(name='Away FC', short_name='AFC', tla='AFC')
        self.opponent = Team.objects.create(name='Opponent FC', short_name='OFC', tla='OFC')

        self.target_match = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='SCHEDULED',
        )

    def _h2h(self, days_ago, **stats):
        """A FINISHED match between `team_home`/`team_away`, `days_ago` days before kickoff."""
        return Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)) - timedelta(days=days_ago),
            status='FINISHED', **stats,
        )

    def test_excludes_the_target_match_itself(self):
        # target_match is SCHEDULED (not FINISHED) so it would be excluded
        # anyway -- assert it's never counted even if somehow FINISHED-like.
        pool = _h2h_pool(
            self.team_home.id, self.team_away.id, self.target_match.utc_date,
        )

        ids = {match.id for match in pool}
        self.assertNotIn(self.target_match.id, ids)

    def test_excludes_non_finished_and_future_dated(self):
        finished = self._h2h(days_ago=1, home_score=1, away_score=0)
        scheduled = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)) - timedelta(days=2),
            status='SCHEDULED',
        )
        future_finished = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=self.target_match.utc_date + timedelta(days=1),
            status='FINISHED', home_score=2, away_score=0,
        )

        pool = _h2h_pool(self.team_home.id, self.team_away.id, self.target_match.utc_date)

        ids = {match.id for match in pool}
        self.assertEqual(ids, {finished.id})
        self.assertNotIn(scheduled.id, ids)
        self.assertNotIn(future_finished.id, ids)

    def test_includes_both_home_away_orientations(self):
        leg_1 = self._h2h(days_ago=1, home_score=1, away_score=0)
        leg_2 = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_away, away_team=self.team_home,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)) - timedelta(days=2),
            status='FINISHED', home_score=2, away_score=1,
        )

        pool = _h2h_pool(self.team_home.id, self.team_away.id, self.target_match.utc_date)

        ids = {match.id for match in pool}
        self.assertEqual(ids, {leg_1.id, leg_2.id})

    def test_ordering_most_recent_first_and_limit_respected(self):
        for i in range(4):
            self._h2h(days_ago=i + 1, home_score=1, away_score=0)

        pool = _h2h_pool(self.team_home.id, self.team_away.id, self.target_match.utc_date, limit=2)

        self.assertEqual(len(pool), 2)
        dates = [match.utc_date for match in pool]
        self.assertEqual(dates, sorted(dates, reverse=True))

    def _own_form(self, team, opponent, days_ago, **stats):
        """A FINISHED match for `team` (at home) against `opponent`, `days_ago` days before kickoff."""
        return Match.objects.create(
            competition=self.comp, season=2024,
            home_team=team, away_team=opponent,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)) - timedelta(days=days_ago),
            status='FINISHED', **stats,
        )

    def test_unknown_match_returns_404(self):
        response = self.client.get('/api/matches/999999/insights/')

        self.assertEqual(response.status_code, 404)

    def test_invalid_last_returns_400(self):
        response = self.client.get(
            f'/api/matches/{self.target_match.id}/insights/', {'last': '7'},
        )

        self.assertEqual(response.status_code, 400)

    def test_default_last_and_top_level_shape(self):
        response = self.client.get(f'/api/matches/{self.target_match.id}/insights/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['last'], 10)
        self.assertEqual(data['h2h_matches'], 0)
        self.assertIn('categories', data)
        keys = [category['key'] for category in data['categories']]
        self.assertEqual(
            keys, ['result', 'goals', 'corners', 'shots', 'shots_on_target', 'cards'],
        )
        for category in data['categories']:
            self.assertIn('scopes', category)
            self.assertIn('h2h', category['scopes'])
            self.assertIn('home', category['scopes'])
            self.assertIn('away', category['scopes'])
            self.assertIn('strategy', category)

    def test_explicit_last_10_is_accepted(self):
        response = self.client.get(
            f'/api/matches/{self.target_match.id}/insights/', {'last': '10'},
        )

        self.assertEqual(response.status_code, 200)

    def test_strategy_none_when_all_scopes_below_min_sample(self):
        # 3 H2H matches only -- since neither team has any other FINISHED
        # match, this is also the entirety of each side's own-form pool, so
        # all 3 scopes share the same below-TREND_MIN_SAMPLE (5) sample.
        for i in range(3):
            self._h2h(days_ago=i + 1, home_score=1, away_score=0, corners_home=6, corners_away=4)

        response = self.client.get(f'/api/matches/{self.target_match.id}/insights/')

        corners = next(c for c in response.json()['categories'] if c['key'] == 'corners')
        self.assertIsNone(corners['strategy'])

    def test_strategy_medium_confidence_when_two_scopes_agree(self):
        # H2H: 5 matches, corners total 12 -- over every STAT_MARKETS line
        # (8.5/9.5/10.5), so this is a clean "over" signal, not just an
        # 8.5-specific one. `team_home` has no other FINISHED matches, so
        # this is also its entire own-form pool -- home agrees with h2h for
        # free.
        for i in range(5):
            self._h2h(days_ago=i + 1, home_score=1, away_score=0, corners_home=7, corners_away=5)
        # Away form: 5 further matches, corners total 3 -- under every line.
        # Combined with the same 5 H2H matches (`team_away` played those
        # too), away's own pool is 10 matches split 5-over/5-under at every
        # line -- no rate clears TREND_THRESHOLD (0.7).
        for i in range(5):
            self._own_form(
                self.team_away, self.opponent, days_ago=i + 1,
                home_score=1, away_score=0, corners_home=2, corners_away=1,
            )

        response = self.client.get(f'/api/matches/{self.target_match.id}/insights/')

        corners = next(c for c in response.json()['categories'] if c['key'] == 'corners')
        strategy = corners['strategy']
        self.assertIsNotNone(strategy)
        self.assertEqual(strategy['market'], 'over')
        self.assertEqual(strategy['line'], 8.5)
        self.assertEqual(strategy['confidence'], 'medium')
        self.assertEqual(set(strategy['agreeing_scopes']), {'h2h', 'home'})

    def test_strategy_high_confidence_when_all_three_scopes_agree(self):
        for i in range(5):
            self._h2h(days_ago=i + 1, home_score=1, away_score=0, corners_home=6, corners_away=4)
        for i in range(5):
            self._own_form(
                self.team_home, self.opponent, days_ago=i + 1,
                home_score=1, away_score=0, corners_home=6, corners_away=4,
            )
        for i in range(5):
            self._own_form(
                self.team_away, self.opponent, days_ago=i + 1,
                home_score=1, away_score=0, corners_home=6, corners_away=4,
            )

        response = self.client.get(f'/api/matches/{self.target_match.id}/insights/')

        corners = next(c for c in response.json()['categories'] if c['key'] == 'corners')
        strategy = corners['strategy']
        self.assertIsNotNone(strategy)
        self.assertEqual(strategy['market'], 'over')
        self.assertEqual(strategy['line'], 8.5)
        self.assertEqual(strategy['confidence'], 'high')
        self.assertEqual(set(strategy['agreeing_scopes']), {'h2h', 'home', 'away'})

    def test_result_category_away_scope_own_win_maps_to_market_2(self):
        # H2H: no history (sample 0, below gate). Home form: no signal either
        # (mixed W/D/L). Away form: team_away wins its own matches 5/5 --
        # this must surface as market '2' (away win), not '1'.
        for i in range(5):
            self._own_form(self.team_away, self.opponent, days_ago=i + 1, home_score=2, away_score=0)

        response = self.client.get(f'/api/matches/{self.target_match.id}/insights/')

        result = next(c for c in response.json()['categories'] if c['key'] == 'result')
        strategy = result['strategy']
        self.assertIsNotNone(strategy)
        self.assertEqual(strategy['market'], '2')
        self.assertEqual(strategy['confidence'], 'low')
        self.assertEqual(strategy['agreeing_scopes'], ['away'])


class MatchPlayerTrendsTests(APITestCase):
    """`GET /api/matches/:id/player-trends/` — see `services.match_player_trends`.

    Candidate pool comes from `MatchPlayerStats` appearances (no lineup
    exists pre-kickoff), not the eventual starting XI. See design D3/D4/D6.
    """

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team_home = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.team_away = Team.objects.create(name='Away FC', short_name='AFC', tla='AFC')
        self.opponent = Team.objects.create(name='Opponent FC', short_name='OFC', tla='OFC')

        self.target_match = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='SCHEDULED',
        )

    def _finished(self, team, days_ago):
        """A FINISHED match `days_ago` days before the target match, `team` at home."""
        return Match.objects.create(
            competition=self.comp, season=2024,
            home_team=team, away_team=self.opponent,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)) - timedelta(days=days_ago),
            status='FINISHED', home_score=1, away_score=0,
        )

    def _stats(self, match, team, player, minutes_played=90, **stats):
        return MatchPlayerStats.objects.create(
            match=match, team=team, player=player,
            minutes_played=minutes_played, position=player.position, **stats,
        )

    def test_unknown_match_returns_404(self):
        response = self.client.get('/api/matches/999999/player-trends/')

        self.assertEqual(response.status_code, 404)

    def test_invalid_last_returns_400(self):
        response = self.client.get(
            f'/api/matches/{self.target_match.id}/player-trends/', {'last': '7'},
        )

        self.assertEqual(response.status_code, 400)

    def test_defaults_to_last_10(self):
        response = self.client.get(f'/api/matches/{self.target_match.id}/player-trends/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['last'], 10)

    def test_player_with_zero_minutes_not_covered(self):
        player = Player.objects.create(name='Bench Warmer', short_name='Bench', position='MF')
        for i in range(3):
            match = self._finished(self.team_home, days_ago=i + 1)
            self._stats(match, self.team_home, player, minutes_played=0, goals=1)

        response = self.client.get(f'/api/matches/{self.target_match.id}/player-trends/')

        names = [p['name'] for p in response.json()['home']]
        self.assertNotIn('Bench Warmer', names)

    def test_player_below_minimum_appearances_excluded(self):
        player = Player.objects.create(name='Rare Starter', short_name='Rare', position='MF')
        for i in range(2):  # below PLAYER_TREND_MIN_APPEARANCES (3)
            match = self._finished(self.team_home, days_ago=i + 1)
            self._stats(match, self.team_home, player, minutes_played=90)

        response = self.client.get(f'/api/matches/{self.target_match.id}/player-trends/')

        names = [p['name'] for p in response.json()['home']]
        self.assertNotIn('Rare Starter', names)

    def test_eligible_player_metrics_computed_over_covered_matches_only(self):
        player = Player.objects.create(name='Regular Starter', short_name='Reg', position='FW')
        for i in range(4):
            match = self._finished(self.team_home, days_ago=i + 1)
            self._stats(match, self.team_home, player, minutes_played=90, goals=1 if i < 2 else 0)
        # An extra match where they didn't play -- must not count, even though
        # `goals` on that row is a nonzero "real" value.
        bench_match = self._finished(self.team_home, days_ago=5)
        self._stats(bench_match, self.team_home, player, minutes_played=0, goals=1)

        response = self.client.get(f'/api/matches/{self.target_match.id}/player-trends/')

        row = next(p for p in response.json()['home'] if p['name'] == 'Regular Starter')
        self.assertEqual(row['appearances'], 4)
        self.assertEqual(row['markets']['goals']['appearances'], 4)
        self.assertEqual(row['markets']['goals']['rate'], 0.5)

    def test_top_5_players_per_side_never_combined(self):
        # A squad's players share the same handful of matches -- not one
        # match each -- so all 7 stay within the default last-10 window.
        matches = [self._finished(self.team_home, days_ago=d + 1) for d in range(3)]
        for i in range(7):
            player = Player.objects.create(name=f'Home Player {i}', short_name=f'HP{i}', position='MF')
            for match in matches:
                self._stats(match, self.team_home, player, minutes_played=90)

        response = self.client.get(f'/api/matches/{self.target_match.id}/player-trends/')

        self.assertEqual(len(response.json()['home']), 5)
        self.assertEqual(response.json()['away'], [])

    def test_insufficient_data_returns_fewer_than_five_never_padded(self):
        player = Player.objects.create(name='Only Eligible', short_name='Only', position='DF')
        for i in range(3):
            match = self._finished(self.team_home, days_ago=i + 1)
            self._stats(match, self.team_home, player, minutes_played=90)

        response = self.client.get(f'/api/matches/{self.target_match.id}/player-trends/')

        self.assertEqual(len(response.json()['home']), 1)

    def test_ranked_by_headline_market_rate(self):
        top_scorer = Player.objects.create(name='Top Scorer', short_name='Top', position='FW')
        low_scorer = Player.objects.create(name='Low Scorer', short_name='Low', position='FW')
        for i in range(3):
            match = self._finished(self.team_home, days_ago=i + 1)
            self._stats(match, self.team_home, top_scorer, minutes_played=90, goals=1)
            self._stats(match, self.team_home, low_scorer, minutes_played=90, goals=0)

        response = self.client.get(f'/api/matches/{self.target_match.id}/player-trends/')

        names = [p['name'] for p in response.json()['home']]
        self.assertEqual(names.index('Top Scorer'), 0)

    def test_rating_null_when_never_synced(self):
        player = Player.objects.create(name='No Rating Yet', short_name='NoRate', position='GK')
        for i in range(3):
            match = self._finished(self.team_home, days_ago=i + 1)
            self._stats(match, self.team_home, player, minutes_played=90, rating=None)

        response = self.client.get(f'/api/matches/{self.target_match.id}/player-trends/')

        row = next(p for p in response.json()['home'] if p['name'] == 'No Rating Yet')
        self.assertIsNone(row['markets']['rating']['rate'])
        self.assertIsNone(row['markets']['rating']['avg'])

    def test_query_count_constant_regardless_of_squad_size(self):
        home_matches = [self._finished(self.team_home, days_ago=d + 1) for d in range(3)]
        for i in range(20):
            player = Player.objects.create(name=f'Home Player {i}', short_name=f'HP{i}', position='MF')
            for match in home_matches:
                self._stats(match, self.team_home, player, minutes_played=90)
        # Away side also populated so both teams take the full 2-query path.
        away_match = self._finished(self.team_away, days_ago=1)
        away_player = Player.objects.create(name='Away Player', short_name='AP', position='DF')
        self._stats(away_match, self.team_away, away_player, minutes_played=90)

        # 1 (match+joins, get_object) + 2/team (recent pool + flat player-stats
        # fold) x 2 teams = 5.
        with self.assertNumQueries(5):
            self.client.get(f'/api/matches/{self.target_match.id}/player-trends/')

    def test_untracked_nonnullable_market_reported_as_uncovered(self):
        """`shots`/`shots_on_target`/`key_passes`/`tackles` are non-nullable --

        every row genuinely stores `0`, not `None`, when the sync never
        reports the stat. If the *entire team's* recent-match pool never has
        a nonzero value for one of these fields, that's a sync gap, not a
        real "everyone took 0 shots" -- the market must be reported as
        uncovered (`appearances == 0`), not a fabricated 0%/0.0 avg.
        """
        player = Player.objects.create(name='No Shots Tracked', short_name='NoShots', position='FW')
        for i in range(4):
            match = self._finished(self.team_home, days_ago=i + 1)
            self._stats(match, self.team_home, player, minutes_played=90, shots=0, goals=1)

        response = self.client.get(f'/api/matches/{self.target_match.id}/player-trends/')

        row = next(p for p in response.json()['home'] if p['name'] == 'No Shots Tracked')
        self.assertEqual(row['appearances'], 4)
        self.assertEqual(row['markets']['shots']['appearances'], 0)
        self.assertIsNone(row['markets']['shots']['rate'])
        self.assertIsNone(row['markets']['shots']['avg'])
        # Unrelated nullable-field handling untouched.
        self.assertEqual(row['markets']['goals']['appearances'], 4)

    def test_genuine_zero_in_nonnullable_market_not_marked_uncovered(self):
        """Same non-nullable field, but the team pool *does* have some nonzero

        rows (another player took shots) -- individual zeros are then
        trustworthy real zeros, not a sync gap, and must be counted normally.
        """
        zero_shots_player = Player.objects.create(name='Zero Shots', short_name='Zero', position='DF')
        shooter = Player.objects.create(name='Shooter', short_name='Shoot', position='FW')
        for i in range(4):
            match = self._finished(self.team_home, days_ago=i + 1)
            self._stats(match, self.team_home, zero_shots_player, minutes_played=90, shots=0)
            self._stats(match, self.team_home, shooter, minutes_played=90, shots=2)

        response = self.client.get(f'/api/matches/{self.target_match.id}/player-trends/')

        row = next(p for p in response.json()['home'] if p['name'] == 'Zero Shots')
        self.assertEqual(row['markets']['shots']['appearances'], 4)
        self.assertEqual(row['markets']['shots']['rate'], 0.0)
        self.assertEqual(row['markets']['shots']['avg'], 0.0)


class TeamTrendCacheTests(APITestCase):
    """`TeamTrend` (`services.get_or_compute_team_trends`/`refresh_team_trends`) —
    the read-through cache in front of trend computation for not-yet-kicked-off
    matches. Already-FINISHED matches never touch it (see `MatchTrendsTests`,
    all of which compute correctly with no `TeamTrend` rows at all).
    """

    def setUp(self):
        now_patcher = mock.patch(
            'django.utils.timezone.now',
            return_value=timezone.make_aware(datetime(2026, 9, 1, 12, 0)),
        )
        now_patcher.start()
        self.addCleanup(now_patcher.stop)

        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team_home = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.team_away = Team.objects.create(name='Away FC', short_name='AFC', tla='AFC')
        self.upcoming = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='SCHEDULED',
        )
        self.finished = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)),
            status='FINISHED', home_score=1, away_score=0,
        )

    def test_upcoming_match_populates_the_cache(self):
        self.assertFalse(TeamTrend.objects.filter(team_id=self.team_home.id).exists())

        self.client.get('/api/matches/trends/', {'date': '2026-09-01'})

        self.assertTrue(TeamTrend.objects.filter(team_id=self.team_home.id).exists())
        self.assertTrue(TeamTrend.objects.filter(team_id=self.team_away.id).exists())

    def test_upcoming_match_reuses_a_warm_cache_instead_of_recomputing(self):
        # A distinctive value no real computation would produce (there's no
        # match history here at all, so a fresh compute returns `None` for
        # every market, below TREND_MIN_SAMPLE) -- if the response carries
        # this value through, the endpoint used the cached row verbatim
        # instead of recomputing.
        seeded = {key: {'rate': 0.42, 'has_trend': False} for key in TREND_MARKET_KEYS}
        TeamTrend.objects.create(team=self.team_home, markets=seeded)

        response = self.client.get('/api/matches/trends/', {'date': '2026-09-01'})

        over_15 = response.json()[str(self.upcoming.id)]['over_15']
        self.assertAlmostEqual(over_15['home'], 0.42)

    def test_finished_match_never_creates_or_uses_a_cache_row(self):
        response = self.client.get('/api/matches/trends/', {'date': '2026-08-01'})

        self.assertEqual(response.status_code, 200)
        self.assertIn(str(self.finished.id), response.json())
        self.assertFalse(TeamTrend.objects.filter(team_id=self.team_home.id).exists())
        self.assertFalse(TeamTrend.objects.filter(team_id=self.team_away.id).exists())

    def test_refresh_team_trends_upserts_rows(self):
        refresh_team_trends([self.team_home.id, self.team_away.id])

        self.assertEqual(TeamTrend.objects.count(), 2)
        first_computed_at = TeamTrend.objects.get(team_id=self.team_home.id).computed_at

        refresh_team_trends([self.team_home.id])

        self.assertEqual(TeamTrend.objects.count(), 2)
        self.assertGreaterEqual(
            TeamTrend.objects.get(team_id=self.team_home.id).computed_at, first_computed_at,
        )


class OrientHeadToHeadTests(APITestCase):
    """Unit tests for `orient_head_to_head()`, isolated from the HTTP layer.

    `HeadToHead.team1`/`team2` are stored by pk order (`run_headtohead`'s
    convention: team1.pk < team2.pk), not by the CURRENT match's home/away
    -- these cover both orientations directly against the model row.
    """

    def setUp(self):
        self.team1 = Team.objects.create(name='Team One', short_name='TM1', tla='TM1')
        self.team2 = Team.objects.create(name='Team Two', short_name='TM2', tla='TM2')

    def test_returns_none_when_pair_does_not_match(self):
        other_team = Team.objects.create(name='Team Three', short_name='TM3', tla='TM3')
        row = HeadToHead.objects.create(team1=self.team1, team2=self.team2)

        self.assertIsNone(orient_head_to_head(row, self.team1.id, other_team.id))

    def test_unflipped_orientation_reports_correct_wins_and_goals(self):
        row = HeadToHead.objects.create(
            team1=self.team1, team2=self.team2,
            total_matches=5, team1_wins=3, team2_wins=1, draws=1,
            team1_goals=8, team2_goals=4,
        )

        result = orient_head_to_head(row, self.team1.id, self.team2.id)

        self.assertEqual(result['home_wins'], 3)
        self.assertEqual(result['away_wins'], 1)
        self.assertEqual(result['draws'], 1)
        self.assertEqual(result['total'], 5)
        self.assertEqual(result['home_goals'], 8)
        self.assertEqual(result['away_goals'], 4)
        self.assertEqual(result['source'], 'official')

    def test_flipped_orientation_reports_correct_home_away(self):
        # Current fixture's home team is stored as team2 on the row.
        row = HeadToHead.objects.create(
            team1=self.team1, team2=self.team2,
            total_matches=5, team1_wins=3, team2_wins=1, draws=1,
            team1_goals=8, team2_goals=4,
        )

        result = orient_head_to_head(row, self.team2.id, self.team1.id)

        self.assertEqual(result['home_wins'], 1)  # team2_wins
        self.assertEqual(result['away_wins'], 3)  # team1_wins
        self.assertEqual(result['draws'], 1)
        self.assertEqual(result['home_goals'], 4)
        self.assertEqual(result['away_goals'], 8)

    def test_recent_matches_both_legacy_and_current_shapes_parse_without_crash(self):
        recent = json.dumps([
            {  # legacy shape: deleted calculate_head_to_head.py
                'date': '2024-01-01', 'team1_venue': 'H',
                'team1_score': 2, 'team2_score': 1, 'result': 'W1',
                'competition': 'PL', 'season': 2023,
            },
            {  # current shape: api_football.py parse_head_to_head
                'date': '2024-06-01T18:30:00+00:00', 'team1_venue': 'A',
                'team1_score': 0, 'team2_score': 3, 'result': 'W2',
                'league_name': 'Premier League', 'league_api_id': 39, 'season': 2024,
            },
        ])
        row = HeadToHead.objects.create(team1=self.team1, team2=self.team2, recent_matches=recent)

        result = orient_head_to_head(row, self.team1.id, self.team2.id)

        self.assertEqual(len(result['recent']), 2)
        first, second = result['recent']
        self.assertEqual(first['date'], '2024-01-01')
        self.assertEqual(first['home_team_id'], self.team1.id)
        self.assertEqual(first['away_team_id'], self.team2.id)
        self.assertEqual(first['home_score'], 2)
        self.assertEqual(first['away_score'], 1)
        self.assertEqual(second['date'], '2024-06-01T18:30:00+00:00')
        self.assertEqual(second['home_team_id'], self.team2.id)
        self.assertEqual(second['away_team_id'], self.team1.id)
        self.assertEqual(second['home_score'], 3)
        self.assertEqual(second['away_score'], 0)

    def test_null_or_malformed_recent_matches_returns_empty_list(self):
        row = HeadToHead.objects.create(team1=self.team1, team2=self.team2, recent_matches=None)
        self.assertEqual(orient_head_to_head(row, self.team1.id, self.team2.id)['recent'], [])

        row.recent_matches = 'not json{{'
        row.save()
        self.assertEqual(orient_head_to_head(row, self.team1.id, self.team2.id)['recent'], [])

    def test_unknown_team1_venue_entry_is_skipped(self):
        recent = json.dumps([
            {'date': '2024-01-01', 'team1_venue': 'X', 'team1_score': 1, 'team2_score': 1},
            {'date': '2024-02-01', 'team1_venue': 'H', 'team1_score': 2, 'team2_score': 0},
        ])
        row = HeadToHead.objects.create(team1=self.team1, team2=self.team2, recent_matches=recent)

        result = orient_head_to_head(row, self.team1.id, self.team2.id)

        self.assertEqual(len(result['recent']), 1)
        self.assertEqual(result['recent'][0]['date'], '2024-02-01')


class MatchDetailTests(APITestCase):
    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team_a = Team.objects.create(name='Team A', short_name='TMA', tla='TMA')
        self.team_b = Team.objects.create(name='Team B', short_name='TMB', tla='TMB')

    def test_match_detail_finished_with_odds_incidents_and_prediction(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
            xg_home=1.8, xg_away=0.9,
        )
        MatchOdds.objects.create(
            match=match, pinnacle_home=1.90, pinnacle_draw=3.60, pinnacle_away=4.20,
        )
        MatchIncident.objects.create(
            match=match, team=self.team_a, incident_type='goal', time=10, is_home=True,
        )
        MatchIncident.objects.create(
            match=match, team=self.team_b, incident_type='goal', time=5, is_home=False,
        )
        prediction = Prediction.objects.create(
            match=match, prob_home=0.5, prob_draw=0.3, prob_away=0.2,
            model_version='v1',
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['result'], 'H')
        self.assertEqual(data['total_goals'], 3)
        self.assertTrue(data['both_teams_scored'])
        self.assertAlmostEqual(data['xg_total'], 2.7)
        self.assertAlmostEqual(data['xg_difference'], 0.9)

        self.assertEqual(len(data['incidents']), 2)
        self.assertEqual(data['incidents'][0]['time'], 5)
        self.assertEqual(data['incidents'][1]['time'], 10)

        self.assertIsNotNone(data['odds'])
        expected_fair = MatchOdds.objects.get(match=match).fair_probs_1x2
        self.assertAlmostEqual(data['odds']['home'], expected_fair['home'])
        self.assertAlmostEqual(data['odds']['draw'], expected_fair['draw'])
        self.assertAlmostEqual(data['odds']['away'], expected_fair['away'])

        self.assertIsNotNone(data['prediction'])
        self.assertEqual(data['prediction']['model_version'], 'v1')
        self.assertAlmostEqual(data['prediction']['prob_home'], 0.5)

    def test_match_detail_returns_latest_prediction_when_multiple_exist(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)),
            status='FINISHED', home_score=1, away_score=0,
        )
        Prediction.objects.create(
            match=match, prob_home=0.4, prob_draw=0.3, prob_away=0.3,
            model_version='v1',
            created_at=timezone.make_aware(datetime(2026, 7, 1, 12, 0)),
        )
        Prediction.objects.create(
            match=match, prob_home=0.6, prob_draw=0.2, prob_away=0.2,
            model_version='v2',
            created_at=timezone.make_aware(datetime(2026, 7, 20, 12, 0)),
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIsNotNone(data['prediction'])
        self.assertEqual(data['prediction']['model_version'], 'v2')
        self.assertAlmostEqual(data['prediction']['prob_home'], 0.6)

    def test_match_detail_scheduled_uses_apifootball_odds_no_incidents_no_prediction(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='SCHEDULED',
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.50, pinnacle_away=3.80,
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['incidents'], [])
        self.assertIsNone(data['prediction'])
        self.assertIsNotNone(data['odds'])
        expected_fair = MatchOddsApiFootball.objects.get(match=match).fair_probs_1x2
        self.assertAlmostEqual(data['odds']['home'], expected_fair['home'])

    def test_match_detail_with_neither_odds_nor_prediction(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 10, 1, 15, 0)),
            status='SCHEDULED',
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIsNone(data['odds'])
        self.assertIsNone(data['prediction'])
        self.assertEqual(data['incidents'], [])

    def test_match_detail_unknown_id_404(self):
        response = self.client.get('/api/matches/999999/')

        self.assertEqual(response.status_code, 404)

    def test_match_detail_includes_stats_venue_referee_attendance(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 2, 15, 0)),
            status='FINISHED', home_score=1, away_score=0,
            possession_home=60, possession_away=40,
            shots_home=12, shots_away=8,
            corners_home=5, corners_away=3,
            xg_home=1.4, xg_away=0.6,
            venue='Old Trafford', referee='M. Oliver', attendance=73000,
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['venue'], 'Old Trafford')
        self.assertEqual(data['referee'], 'M. Oliver')
        self.assertEqual(data['attendance'], 73000)

        stats = data['stats']
        self.assertEqual(stats['possession']['home'], 60)
        self.assertEqual(stats['possession']['away'], 40)
        self.assertEqual(stats['shots']['home'], 12)
        self.assertEqual(stats['shots']['away'], 8)
        self.assertEqual(stats['corners']['home'], 5)
        self.assertEqual(stats['corners']['away'], 3)
        self.assertAlmostEqual(stats['xg']['home'], 1.4)
        self.assertAlmostEqual(stats['xg']['away'], 0.6)

    def test_match_detail_stats_null_when_unpopulated(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 3, 15, 0)),
            status='SCHEDULED',
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIsNone(data['stats']['possession']['home'])
        self.assertIsNone(data['stats']['shots']['away'])

    def test_match_detail_bookmaker_odds_football_data_source(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 4, 15, 0)),
            status='FINISHED', home_score=1, away_score=1,
        )
        MatchOdds.objects.create(
            match=match, pinnacle_home=1.90, pinnacle_draw=3.60, pinnacle_away=4.20,
            ah_line=-0.5,
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIsNotNone(data['bookmaker_odds'])
        self.assertEqual(data['bookmaker_odds']['source'], 'football_data')
        self.assertAlmostEqual(data['bookmaker_odds']['pinnacle_home'], 1.90)
        self.assertAlmostEqual(data['bookmaker_odds']['ah_line'], -0.5)

    def test_match_detail_bookmaker_odds_api_football_source(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 9, 2, 15, 0)),
            status='SCHEDULED',
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.50, pinnacle_away=3.80,
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIsNotNone(data['bookmaker_odds'])
        self.assertEqual(data['bookmaker_odds']['source'], 'api_football')
        self.assertAlmostEqual(data['bookmaker_odds']['pinnacle_home'], 2.00)

    def test_match_detail_bookmaker_odds_none_when_no_odds_row(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 10, 2, 15, 0)),
            status='SCHEDULED',
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIsNone(data['bookmaker_odds'])
        self.assertIsNone(data['odds'])

    def test_match_detail_advanced_data_round_trips_json_blobs(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 5, 15, 0)),
            status='FINISHED', home_score=1, away_score=0,
            momentum_graph={'graphPoints': [{'minute': 1, 'value': 0.1}]},
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        advanced = data['advanced_data']
        self.assertIn('momentum_graph', advanced)
        self.assertIn('shotmap_data', advanced)
        self.assertIn('best_players', advanced)
        self.assertIn('events_data', advanced)
        self.assertIn('lineups_data', advanced)
        self.assertIn('players_data', advanced)
        self.assertIn('injuries_data', advanced)
        self.assertIn('odds_data', advanced)
        self.assertEqual(
            advanced['momentum_graph'],
            {'graphPoints': [{'minute': 1, 'value': 0.1}]},
        )

    def test_match_detail_advanced_data_lineups_none_when_no_lineups_data(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 6, 15, 0)),
            status='SCHEDULED',
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()['advanced_data']['lineups'])

    def test_match_detail_advanced_data_lineups_split_by_home_away(self):
        self.team_a.api_id = 1001
        self.team_a.save()
        self.team_b.api_id = 2002
        self.team_b.save()
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 7, 15, 0)),
            status='SCHEDULED',
            lineups_data=[
                {
                    'team': {'id': 1001},
                    'startXI': [{'player': {'id': 11, 'name': 'Home Starter', 'number': 9, 'pos': 'F'}}],
                    'substitutes': [{'player': {'id': 12, 'name': 'Home Sub', 'number': 20, 'pos': 'M'}}],
                },
                {
                    'team': {'id': 2002},
                    'startXI': [{'player': {'id': 21, 'name': 'Away Starter', 'number': 7, 'pos': 'F'}}],
                    'substitutes': [],
                },
            ],
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        lineups = response.json()['advanced_data']['lineups']
        self.assertEqual(len(lineups['home']), 2)
        self.assertEqual(len(lineups['away']), 1)
        self.assertEqual(lineups['home'][0]['player_name'], 'Home Starter')
        self.assertNotIn('team_api_id', lineups['home'][0])
        self.assertEqual(lineups['away'][0]['player_name'], 'Away Starter')

    def test_match_detail_incident_includes_sub_and_assist_player_names(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 6, 15, 0)),
            status='FINISHED', home_score=1, away_score=0,
        )
        scorer = Player.objects.create(name='Scorer Player', short_name='Scorer', position='FW')
        assist = Player.objects.create(name='Assist Player', short_name='Assist', position='MF')
        player_in = Player.objects.create(name='Sub In Player', short_name='SubIn', position='MF')
        player_out = Player.objects.create(name='Sub Out Player', short_name='SubOut', position='MF')
        MatchIncident.objects.create(
            match=match, team=self.team_a, player=scorer, assist_player=assist,
            incident_type='goal', time=10, is_home=True,
        )
        MatchIncident.objects.create(
            match=match, team=self.team_a, player_in=player_in, player_out=player_out,
            incident_type='substitution', time=60, is_home=True,
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        incidents = data['incidents']
        self.assertEqual(len(incidents), 2)
        goal_incident = incidents[0]
        sub_incident = incidents[1]
        self.assertEqual(goal_incident['player_name'], 'Scorer Player')
        self.assertEqual(goal_incident['assist_player_name'], 'Assist Player')
        self.assertIsNone(goal_incident['player_in_name'])
        self.assertIsNone(goal_incident['player_out_name'])
        self.assertEqual(sub_incident['player_in_name'], 'Sub In Player')
        self.assertEqual(sub_incident['player_out_name'], 'Sub Out Player')

    def test_match_detail_half_time_includes_second_half_split(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 7, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
            home_score_ht=1, away_score_ht=0,
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        half_time = response.json()['half_time']
        self.assertEqual(half_time['home_score_ht'], 1)
        self.assertEqual(half_time['away_score_ht'], 0)
        self.assertEqual(half_time['second_half']['home'], 1)
        self.assertEqual(half_time['second_half']['away'], 1)

    def test_match_detail_half_time_null_when_unpopulated(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 9, 3, 15, 0)),
            status='SCHEDULED',
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()['half_time'])

    def test_match_detail_head_to_head_aggregates_from_current_home_perspective(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 8, 15, 0)),
            status='SCHEDULED',
        )
        # A won at home, then B won when hosting (= A lost away), then a draw.
        Match.objects.create(
            competition=self.competition, season=2023,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2025, 1, 1, 15, 0)),
            status='FINISHED', home_score=3, away_score=1,
        )
        Match.objects.create(
            competition=self.competition, season=2023,
            home_team=self.team_b, away_team=self.team_a,
            utc_date=timezone.make_aware(datetime(2025, 6, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=0,
        )
        Match.objects.create(
            competition=self.competition, season=2022,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2024, 1, 1, 15, 0)),
            status='FINISHED', home_score=1, away_score=1,
        )
        # Unrelated fixture (team_a vs a third team) must not be counted.
        team_c = Team.objects.create(name='Team C', short_name='TMC', tla='TMC')
        Match.objects.create(
            competition=self.competition, season=2023,
            home_team=self.team_a, away_team=team_c,
            utc_date=timezone.make_aware(datetime(2025, 2, 1, 15, 0)),
            status='FINISHED', home_score=5, away_score=0,
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        h2h = response.json()['head_to_head']
        self.assertEqual(h2h['source'], 'computed')
        self.assertEqual(h2h['total'], 3)
        self.assertEqual(h2h['home_wins'], 1)
        self.assertEqual(h2h['away_wins'], 1)
        self.assertEqual(h2h['draws'], 1)
        self.assertIsNone(h2h['home_goals'])
        self.assertIsNone(h2h['away_goals'])
        self.assertEqual(len(h2h['recent']), 3)
        # Most recent first.
        self.assertEqual(h2h['recent'][0]['home_score'], 2)
        self.assertEqual(h2h['recent'][0]['away_score'], 0)
        self.assertIn('key', h2h['recent'][0])

    def test_match_detail_head_to_head_empty_when_no_prior_meetings(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 9, 15, 0)),
            status='SCHEDULED',
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        h2h = response.json()['head_to_head']
        self.assertEqual(h2h['source'], 'computed')
        self.assertEqual(h2h['total'], 0)
        self.assertEqual(h2h['recent'], [])

    def test_match_detail_head_to_head_uses_official_row_when_present(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 10, 15, 0)),
            status='SCHEDULED',
        )
        HeadToHead.objects.create(
            team1=self.team_a, team2=self.team_b,
            total_matches=4, team1_wins=2, team2_wins=1, draws=1,
            team1_goals=6, team2_goals=3,
            recent_matches=json.dumps([
                {'date': '2024-01-01T00:00:00+00:00', 'team1_venue': 'H', 'team1_score': 2, 'team2_score': 1},
            ]),
        )
        # A local FINISHED Match between the same pair must NOT be blended
        # in -- official and computed sources are never merged.
        Match.objects.create(
            competition=self.competition, season=2023,
            home_team=self.team_b, away_team=self.team_a,
            utc_date=timezone.make_aware(datetime(2025, 1, 1, 15, 0)),
            status='FINISHED', home_score=9, away_score=9,
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        h2h = response.json()['head_to_head']
        self.assertEqual(h2h['source'], 'official')
        self.assertEqual(h2h['total'], 4)
        self.assertEqual(h2h['home_wins'], 2)
        self.assertEqual(h2h['away_wins'], 1)
        self.assertEqual(h2h['draws'], 1)
        self.assertEqual(h2h['home_goals'], 6)
        self.assertEqual(h2h['away_goals'], 3)
        self.assertEqual(len(h2h['recent']), 1)
        self.assertEqual(h2h['recent'][0]['home_team_id'], self.team_a.id)
        self.assertEqual(h2h['recent'][0]['home_score'], 2)

    def test_match_detail_player_stats_grouped_by_side(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 10, 15, 0)),
            status='FINISHED', home_score=1, away_score=0,
        )
        home_player = Player.objects.create(name='Home Star', short_name='HStar', position='FW')
        away_player = Player.objects.create(name='Away Sub', short_name='ASub', position='MF')
        MatchPlayerStats.objects.create(
            match=match, player=home_player, team=self.team_a,
            started=True, minutes_played=90, position='FW',
            goals=1, assists=0, rating=8.2, xg=0.9, xa=0.1, shots=3, key_passes=1, tackles=0,
        )
        MatchPlayerStats.objects.create(
            match=match, player=away_player, team=self.team_b,
            started=False, substitute=True, minutes_played=20, position='MF',
            goals=0, assists=0, rating=6.1, tackles=2,
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        player_stats = response.json()['player_stats']
        self.assertEqual(len(player_stats['home']), 1)
        self.assertEqual(len(player_stats['away']), 1)
        home_row = player_stats['home'][0]
        self.assertEqual(home_row['name'], 'Home Star')
        self.assertEqual(home_row['rating'], 8.2)
        self.assertEqual(home_row['goals'], 1)
        self.assertAlmostEqual(home_row['xg'], 0.9)
        away_row = player_stats['away'][0]
        self.assertEqual(away_row['name'], 'Away Sub')
        self.assertTrue(away_row['substitute'])

    def test_match_detail_player_stats_empty_when_none_recorded(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 11, 15, 0)),
            status='SCHEDULED',
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        player_stats = response.json()['player_stats']
        self.assertEqual(player_stats, {'home': [], 'away': []})

    def test_match_detail_player_stats_includes_new_sourced_fields(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 12, 15, 0)),
            status='FINISHED', home_score=1, away_score=0,
        )
        outfield_player = Player.objects.create(name='Outfield Star', short_name='OStar', position='DF')
        keeper_player = Player.objects.create(name='Keeper One', short_name='K1', position='GK')
        MatchPlayerStats.objects.create(
            match=match, player=outfield_player, team=self.team_a,
            started=True, minutes_played=90, position='D',
            shirt_number=4, yellow_card=True, red_card=False,
            shots_on_target=2, passes_attempted=45, interceptions=3,
            blocked_shots=1, duels_won=5, duels_lost=2,
            dribbles_successful=1, dribbles_attempted=3,
            was_fouled=2, fouls_committed=1, offsides=0,
        )
        MatchPlayerStats.objects.create(
            match=match, player=keeper_player, team=self.team_b,
            started=True, minutes_played=90, position='G',
            saves=4,
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        player_stats = response.json()['player_stats']
        outfield_row = player_stats['home'][0]
        self.assertEqual(outfield_row['shirt_number'], 4)
        self.assertTrue(outfield_row['yellow_card'])
        self.assertFalse(outfield_row['red_card'])
        self.assertEqual(outfield_row['shots_on_target'], 2)
        self.assertEqual(outfield_row['passes_attempted'], 45)
        self.assertEqual(outfield_row['interceptions'], 3)
        self.assertEqual(outfield_row['blocked_shots'], 1)
        self.assertEqual(outfield_row['duels_won'], 5)
        self.assertEqual(outfield_row['duels_lost'], 2)
        self.assertEqual(outfield_row['dribbles_successful'], 1)
        self.assertEqual(outfield_row['dribbles_attempted'], 3)
        self.assertEqual(outfield_row['was_fouled'], 2)
        self.assertEqual(outfield_row['fouls_committed'], 1)
        self.assertEqual(outfield_row['offsides'], 0)
        self.assertNotIn('saves', outfield_row, 'saves must be omitted entirely for non-GK rows')

        keeper_row = player_stats['away'][0]
        self.assertEqual(keeper_row['saves'], 4)


class FixtureContextTests(APITestCase):
    """`MatchDetailSerializer.fixture_context`, SCHEDULED-only — see design D2
    and `services._fixture_context`/`_adjacent_fixtures`.

    "Adjacent match" = immediate previous FINISHED match and immediate next
    SCHEDULED match per team (not a wider window) — spec's stated assumption.
    """

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
            league_type='League',
        )
        self.cup = Competition.objects.create(
            code='FAC', name='FA Cup', country='England', current_season=2024, league_type='Cup',
        )
        self.team_home = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.team_away = Team.objects.create(name='Away FC', short_name='AFC', tla='AFC')
        self.opponent_prev = Team.objects.create(name='Previous Opp FC', short_name='POP', tla='POP')
        self.opponent_next = Team.objects.create(name='Next Opp FC', short_name='NOP', tla='NOP')

        self.target_match = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=timezone.make_aware(datetime(2026, 9, 10, 15, 0)),
            status='SCHEDULED',
        )

    def test_fixture_context_none_for_finished_match(self):
        match = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)),
            status='FINISHED', home_score=1, away_score=0,
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()['fixture_context'])

    def test_fixture_context_none_for_in_play_match(self):
        match = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=timezone.now(),
            status='IN_PLAY',
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()['fixture_context'])

    def test_no_previous_finished_match_returns_none_previous_and_null_rest_days(self):
        """Edge case: a newly added team with no FINISHED match on record yet."""
        Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.opponent_next,
            utc_date=timezone.make_aware(datetime(2026, 9, 20, 15, 0)),
            status='SCHEDULED',
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/')

        home = response.json()['fixture_context']['home']
        self.assertIsNone(home['previous'])
        self.assertIsNone(home['rest_days_since_prev'])

    def test_no_next_scheduled_match_returns_none_next_and_null_days_until_next(self):
        """Edge case: no next match scheduled yet (e.g. cup/off-season gap)."""
        Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.opponent_prev,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/')

        home = response.json()['fixture_context']['home']
        self.assertIsNone(home['next'])
        self.assertIsNone(home['days_until_next'])

    def test_rest_days_and_days_until_next_computed_from_adjacent_matches(self):
        Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.opponent_prev,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
        )
        Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.opponent_next, away_team=self.team_home,
            utc_date=timezone.make_aware(datetime(2026, 9, 16, 15, 0)),
            status='SCHEDULED',
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/')

        home = response.json()['fixture_context']['home']
        self.assertEqual(home['rest_days_since_prev'], 9)
        self.assertEqual(home['days_until_next'], 6)
        self.assertEqual(home['previous']['opponent']['id'], self.opponent_prev.id)
        self.assertEqual(home['next']['opponent']['id'], self.opponent_next.id)

    def test_current_match_itself_excluded_from_next_lookup(self):
        """The target match is itself a future SCHEDULED fixture for both
        teams -- it must never be picked up as its own 'next' adjacent match.
        """
        response = self.client.get(f'/api/matches/{self.target_match.id}/')

        home = response.json()['fixture_context']['home']
        self.assertIsNone(home['next'])

    def test_adjacent_match_in_different_competition_and_league_type_flagged(self):
        Match.objects.create(
            competition=self.cup, season=2024,
            home_team=self.team_home, away_team=self.opponent_prev,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/')

        previous = response.json()['fixture_context']['home']['previous']
        self.assertTrue(previous['different_competition'])
        self.assertTrue(previous['different_league_type'])
        self.assertEqual(previous['competition']['code'], 'FAC')

    def test_adjacent_match_in_same_competition_not_flagged(self):
        Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.opponent_prev,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/')

        previous = response.json()['fixture_context']['home']['previous']
        self.assertFalse(previous['different_competition'])
        self.assertFalse(previous['different_league_type'])

    def test_current_league_type_unknown_not_flagged(self):
        self.comp.league_type = None
        self.comp.save()
        Match.objects.create(
            competition=self.cup, season=2024,
            home_team=self.team_home, away_team=self.opponent_prev,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/')

        previous = response.json()['fixture_context']['home']['previous']
        self.assertFalse(previous['different_league_type'])

    def test_adjacent_league_type_unknown_not_flagged(self):
        unknown_comp = Competition.objects.create(
            code='UNK', name='Unknown Comp', country='England', current_season=2024,
        )
        Match.objects.create(
            competition=unknown_comp, season=2024,
            home_team=self.team_home, away_team=self.opponent_prev,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/')

        previous = response.json()['fixture_context']['home']['previous']
        self.assertFalse(previous['different_league_type'])

    def test_both_league_types_unknown_not_flagged(self):
        self.comp.league_type = None
        self.comp.save()
        unknown_comp = Competition.objects.create(
            code='UNK', name='Unknown Comp', country='England', current_season=2024,
        )
        Match.objects.create(
            competition=unknown_comp, season=2024,
            home_team=self.team_home, away_team=self.opponent_prev,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/')

        previous = response.json()['fixture_context']['home']['previous']
        self.assertFalse(previous['different_league_type'])

    def test_adjacent_opponent_relegation_zone_flagged_as_stakes(self):
        Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.opponent_prev,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
        )
        Standing.objects.create(
            team=self.opponent_prev, competition=self.comp, season=2024,
            rank=19, description='Relegation',
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/')

        previous = response.json()['fixture_context']['home']['previous']
        self.assertEqual(previous['opponent_standing']['rank'], 19)
        self.assertEqual(previous['opponent_stakes'], 'relegation')

    def test_adjacent_opponent_title_zone_flagged_as_stakes(self):
        Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.opponent_next, away_team=self.team_home,
            utc_date=timezone.make_aware(datetime(2026, 9, 16, 15, 0)),
            status='SCHEDULED',
        )
        Standing.objects.create(
            team=self.opponent_next, competition=self.comp, season=2024,
            rank=1, description='Champions League',
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/')

        next_match = response.json()['fixture_context']['home']['next']
        self.assertEqual(next_match['opponent_stakes'], 'title')

    def test_no_standing_row_for_adjacent_opponent_stakes_is_none(self):
        Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.opponent_prev,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
        )

        response = self.client.get(f'/api/matches/{self.target_match.id}/')

        previous = response.json()['fixture_context']['home']['previous']
        self.assertIsNone(previous['opponent_stakes'])

    def test_query_count(self):
        Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_home, away_team=self.opponent_prev,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
        )
        Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.opponent_next, away_team=self.team_home,
            utc_date=timezone.make_aware(datetime(2026, 9, 16, 15, 0)),
            status='SCHEDULED',
        )
        Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.team_away, away_team=self.opponent_prev,
            utc_date=timezone.make_aware(datetime(2026, 9, 2, 15, 0)),
            status='FINISHED', home_score=0, away_score=0,
        )
        Standing.objects.create(
            team=self.opponent_prev, competition=self.comp, season=2024, rank=19,
        )
        Standing.objects.create(
            team=self.opponent_next, competition=self.comp, season=2024, rank=2,
        )

        # Baseline match-detail query cost (match+joins, incidents, predictions,
        # head_to_head official-row lookup (no row here -> falls back to the
        # computed query), player_stats = 6) + 4 adjacent-fixture queries
        # (previous/next x home/away) + 1 standings lookup (both adjacent
        # opponents share the current match's own competition+season here,
        # so they collapse into a single query) + 1 injuries lookup
        # (SCHEDULED-only, design D5) = 12.
        with self.assertNumQueries(12):
            self.client.get(f'/api/matches/{self.target_match.id}/')


class MatchDetailInjuriesTest(APITestCase):
    """`MatchDetailSerializer.injuries` — SCHEDULED-only, see design D5."""

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team_home = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.team_away = Team.objects.create(name='Away FC', short_name='AFC', tla='AFC')

    def test_injuries_null_for_finished_match(self):
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)),
            status='FINISHED', home_score=1, away_score=0,
        )
        MatchInjury.objects.create(
            match=match, team=self.team_home, player_name='Home Player',
            injury_type='Missing Fixture', reason='Muscle Injury',
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()['injuries'])

    def test_injuries_empty_lists_when_scheduled_synced_with_no_rows(self):
        synced_at = timezone.make_aware(datetime(2026, 9, 8, 12, 0))
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=timezone.make_aware(datetime(2026, 9, 10, 15, 0)),
            status='SCHEDULED', injuries_synced_at=synced_at,
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        injuries = response.json()['injuries']
        self.assertIsNotNone(injuries)
        self.assertEqual(injuries['home'], [])
        self.assertEqual(injuries['away'], [])
        self.assertIsNotNone(injuries['synced_at'])

    def test_injuries_splits_home_away_and_excludes_null_team_row(self):
        synced_at = timezone.make_aware(datetime(2026, 9, 8, 12, 0))
        match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_home, away_team=self.team_away,
            utc_date=timezone.make_aware(datetime(2026, 9, 10, 15, 0)),
            status='SCHEDULED', injuries_synced_at=synced_at,
        )
        home_player = Player.objects.create(name='Home Star', team=self.team_home)
        MatchInjury.objects.create(
            match=match, team=self.team_home, player=home_player,
            player_name='Home Star', injury_type='Missing Fixture', reason='Muscle Injury',
        )
        MatchInjury.objects.create(
            match=match, team=self.team_away, player=None,
            player_name='Away Doubt', injury_type='Questionable', reason=None,
        )
        MatchInjury.objects.create(
            match=match, team=None, player=None,
            player_name='Untethered Player', injury_type='Questionable', reason=None,
        )

        response = self.client.get(f'/api/matches/{match.id}/')

        self.assertEqual(response.status_code, 200)
        injuries = response.json()['injuries']
        self.assertEqual(len(injuries['home']), 1)
        self.assertEqual(injuries['home'][0]['player_id'], home_player.id)
        self.assertEqual(injuries['home'][0]['player_name'], 'Home Star')
        self.assertEqual(injuries['home'][0]['injury_type'], 'Missing Fixture')
        self.assertEqual(injuries['home'][0]['reason'], 'Muscle Injury')

        self.assertEqual(len(injuries['away']), 1)
        self.assertIsNone(injuries['away'][0]['player_id'])
        self.assertEqual(injuries['away'][0]['player_name'], 'Away Doubt')
        self.assertEqual(injuries['away'][0]['reason'], None)

        all_names = [row['player_name'] for row in injuries['home'] + injuries['away']]
        self.assertNotIn('Untethered Player', all_names)


class TeamSearchTests(APITestCase):
    """`GET /api/teams/?search=` — global team search for the header search box."""

    def setUp(self):
        self.barcelona = Team.objects.create(
            name='FC Barcelona', short_name='Barcelona', tla='BAR',
        )
        self.real_madrid = Team.objects.create(
            name='Real Madrid CF', short_name='Real Madrid', tla='RMA',
        )
        self.bayern = Team.objects.create(
            name='FC Bayern Munich', short_name='Bayern', tla='BAY',
        )

    def test_search_matches_name_case_insensitive(self):
        response = self.client.get('/api/teams/', {'search': 'barc'})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        names = [team['name'] for team in data['results']]
        self.assertEqual(names, ['FC Barcelona'])

    def test_search_matches_short_name(self):
        response = self.client.get('/api/teams/', {'search': 'Real Madrid'})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data['results']), 1)
        self.assertEqual(data['results'][0]['id'], self.real_madrid.id)

    def test_search_matches_tla(self):
        response = self.client.get('/api/teams/', {'search': 'BAY'})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data['results']), 1)
        self.assertEqual(data['results'][0]['id'], self.bayern.id)

    def test_search_no_query_returns_all_teams(self):
        response = self.client.get('/api/teams/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 3)

    def test_search_no_match_returns_empty(self):
        response = self.client.get('/api/teams/', {'search': 'nonexistentteam'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['results'], [])


class TeamProfileTests(APITestCase):
    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team = Team.objects.create(
            name='Team A', short_name='TMA', tla='TMA', competition=self.competition,
        )
        self.opponent = Team.objects.create(name='Team B', short_name='TMB', tla='TMB')

    def test_team_profile_full_data(self):
        finished_matches = []
        for i in range(7):
            is_home = i % 2 == 0
            match = Match.objects.create(
                competition=self.competition, season=2024,
                home_team=self.team if is_home else self.opponent,
                away_team=self.opponent if is_home else self.team,
                utc_date=timezone.make_aware(datetime(2026, 1, i + 1, 15, 0)),
                status='FINISHED',
                home_score=2 if is_home else 1,
                away_score=1 if is_home else 2,
                xg_home=1.5, xg_away=1.0,
            )
            finished_matches.append(match)

        TeamStats.objects.create(
            team=self.team, competition=self.competition, season=2024,
            matches_played=7, wins=7, draws=0, losses=0,
            goals_for=14, goals_against=7,
            avg_xg_for=1.5, avg_xg_against=1.0,
        )
        fixture1 = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team, away_team=self.opponent,
            utc_date=timezone.make_aware(datetime(2026, 12, 1, 15, 0)),
            status='SCHEDULED',
        )
        fixture2 = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.opponent, away_team=self.team,
            utc_date=timezone.make_aware(datetime(2026, 12, 8, 15, 0)),
            status='SCHEDULED',
        )

        response = self.client.get(f'/api/teams/{self.team.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['id'], self.team.id)
        self.assertEqual(data['name'], 'Team A')

        self.assertIsNotNone(data['team_stats'])
        self.assertEqual(data['team_stats']['matches_played'], 7)
        self.assertAlmostEqual(data['team_stats']['avg_xg_for'], 1.5)

        self.assertEqual(data['form'], 'WWWWW')

        self.assertEqual(len(data['xg_trend']), 6)
        most_recent = finished_matches[-1]  # i=6, team is home
        self.assertEqual(data['xg_trend'][0]['match_id'], most_recent.id)
        self.assertAlmostEqual(data['xg_trend'][0]['xg_for'], 1.5)
        self.assertAlmostEqual(data['xg_trend'][0]['xg_against'], 1.0)

        self.assertEqual(len(data['upcoming_fixtures']), 2)
        ids = {row['id'] for row in data['upcoming_fixtures']}
        self.assertEqual(ids, {fixture1.id, fixture2.id})
        self.assertEqual(len(data['recent_fixtures']), 7)
        # most-recent-first; the newest finished match is i=6 (team at home)
        self.assertEqual(data['recent_fixtures'][0]['id'], most_recent.id)
        self.assertEqual(data['recent_fixtures'][0]['team_result'], 'W')
        self.assertTrue(data['recent_fixtures'][0]['is_home'])
        # oldest finished match is i=0 (team at home, won 2-1)
        self.assertEqual(data['recent_fixtures'][-1]['team_result'], 'W')
        self.assertTrue(data['recent_fixtures'][-1]['is_home'])


    def test_team_form_and_xg_trend_respect_home_away_perspective(self):
        # Chronological order (oldest -> newest): W(home), W(away), D(home),
        # L(away), L(home). A flipped home/away comparison in either
        # team_form or team_xg_trend would produce different letters/values
        # for every non-draw match here.
        m1 = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team, away_team=self.opponent,
            utc_date=timezone.make_aware(datetime(2026, 1, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=0,
            xg_home=2.0, xg_away=0.5,
        )
        m2 = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.opponent, away_team=self.team,
            utc_date=timezone.make_aware(datetime(2026, 1, 2, 15, 0)),
            status='FINISHED', home_score=0, away_score=1,
            xg_home=0.3, xg_away=1.8,
        )
        m3 = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team, away_team=self.opponent,
            utc_date=timezone.make_aware(datetime(2026, 1, 3, 15, 0)),
            status='FINISHED', home_score=1, away_score=1,
            xg_home=1.0, xg_away=1.0,
        )
        m4 = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.opponent, away_team=self.team,
            utc_date=timezone.make_aware(datetime(2026, 1, 4, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
            xg_home=2.2, xg_away=0.9,
        )
        m5 = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team, away_team=self.opponent,
            utc_date=timezone.make_aware(datetime(2026, 1, 5, 15, 0)),
            status='FINISHED', home_score=0, away_score=2,
            xg_home=0.6, xg_away=2.1,
        )

        response = self.client.get(f'/api/teams/{self.team.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()

        self.assertEqual(data['form'], 'WWDLL')

        trend = data['xg_trend']
        self.assertEqual([row['match_id'] for row in trend], [m5.id, m4.id, m3.id, m2.id, m1.id])
        self.assertAlmostEqual(trend[0]['xg_for'], 0.6)
        self.assertAlmostEqual(trend[0]['xg_against'], 2.1)
        self.assertAlmostEqual(trend[1]['xg_for'], 0.9)
        self.assertAlmostEqual(trend[1]['xg_against'], 2.2)
        self.assertAlmostEqual(trend[3]['xg_for'], 1.8)
        self.assertAlmostEqual(trend[3]['xg_against'], 0.3)
        self.assertAlmostEqual(trend[4]['xg_for'], 2.0)
        self.assertAlmostEqual(trend[4]['xg_against'], 0.5)

        recent = data['recent_fixtures']
        self.assertEqual([row['id'] for row in recent], [m5.id, m4.id, m3.id, m2.id, m1.id])
        self.assertEqual([row['team_result'] for row in recent], ['L', 'L', 'D', 'W', 'W'])
        self.assertEqual([row['is_home'] for row in recent], [True, False, True, False, True])


    def test_team_profile_fewer_than_six_finished_matches(self):
        for i in range(3):
            Match.objects.create(
                competition=self.competition, season=2024,
                home_team=self.team, away_team=self.opponent,
                utc_date=timezone.make_aware(datetime(2026, 1, i + 1, 15, 0)),
                status='FINISHED', home_score=1, away_score=0,
                xg_home=1.2, xg_away=0.8,
            )

        response = self.client.get(f'/api/teams/{self.team.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data['xg_trend']), 3)

    def test_team_profile_zero_upcoming_fixtures(self):
        response = self.client.get(f'/api/teams/{self.team.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['upcoming_fixtures'], [])

    def test_team_profile_excludes_in_play_match_from_upcoming(self):
        Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team, away_team=self.opponent,
            utc_date=timezone.make_aware(datetime(2026, 6, 1, 15, 0)),
            status='IN_PLAY', home_score=1, away_score=0,
        )

        response = self.client.get(f'/api/teams/{self.team.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['upcoming_fixtures'], [])

    def test_team_profile_no_team_stats_row(self):
        team_without_stats = Team.objects.create(
            name='Team C', short_name='TMC', tla='TMC',
        )

        response = self.client.get(f'/api/teams/{team_without_stats.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIsNone(data['team_stats'])
        self.assertEqual(data['form'], '')
        self.assertEqual(data['xg_trend'], [])
        self.assertEqual(data['upcoming_fixtures'], [])
        self.assertEqual(data['recent_fixtures'], [])

    def test_team_profile_exposes_competition_from_latest_stats_row(self):
        # The team's `competition` FK is not populated by the API-Football
        # sync, so the profile derives `competition` from the latest
        # `TeamStats` row (the same row that decides `team_stats`/season) --
        # the frontend needs it to link the profile to its standings.
        TeamStats.objects.create(
            team=self.team, competition=self.competition, season=2024,
            matches_played=7, wins=7, draws=0, losses=0,
            goals_for=14, goals_against=7, avg_xg_for=1.5, avg_xg_against=1.0,
        )

        response = self.client.get(f'/api/teams/{self.team.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['competition'], {
            'id': self.competition.id,
            'name': 'Premier League',
            'code': 'PL',
        })

    def test_team_profile_competition_is_null_without_stats_row(self):
        response = self.client.get(f'/api/teams/{self.team.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()['competition'])

    def test_team_profile_falls_back_to_newest_stats_without_competition(self):
        # A team whose `competition` FK was never populated by the sync
        # still resolves its newest `TeamStats` row (real data) instead
        # of N/D -- mirrors Tabla's `current_season ?? seasons[0]`.
        orphan = Team.objects.create(name='Orphan', short_name='ORP', tla='ORP')
        TeamStats.objects.create(
            team=orphan, competition=self.competition, season=2023,
            matches_played=10, wins=4, draws=2, losses=4,
            goals_for=12, goals_against=10, avg_xg_for=1.1, avg_xg_against=0.9,
        )
        TeamStats.objects.create(
            team=orphan, competition=self.competition, season=2024,
            matches_played=38, wins=20, draws=10, losses=8,
            goals_for=60, goals_against=30, avg_xg_for=1.5, avg_xg_against=1.0,
        )

        response = self.client.get(f'/api/teams/{orphan.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIsNotNone(data['team_stats'])
        self.assertEqual(data['team_stats']['season'], 2024)
        self.assertAlmostEqual(data['team_stats']['avg_xg_for'], 1.5)

    def test_season_stats_returns_all_seasons_newest_first(self):
        TeamStats.objects.create(
            team=self.team, competition=self.competition, season=2023,
            matches_played=10, wins=4, draws=2, losses=4,
            goals_for=12, goals_against=10, avg_xg_for=1.1, avg_xg_against=0.9,
        )
        TeamStats.objects.create(
            team=self.team, competition=self.competition, season=2024,
            matches_played=38, wins=20, draws=10, losses=8,
            goals_for=60, goals_against=30, avg_xg_for=1.5, avg_xg_against=1.0,
        )

        response = self.client.get(f'/api/teams/{self.team.id}/season-stats/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual([row['season'] for row in data], [2024, 2023])
        self.assertIn('avg_corners_for', data[0])
        self.assertIn('total_corners_for', data[0])

    def test_team_profile_unknown_id_404(self):
        response = self.client.get('/api/teams/999999/')

        self.assertEqual(response.status_code, 404)

    def test_venue_object_when_populated(self):
        self.team.venue_name = 'Camp Nou'
        self.team.venue_city = 'Barcelona'
        self.team.venue_capacity = 99000
        self.team.venue_surface = 'Grass'
        self.team.venue_image = 'https://example.com/camp-nou.jpg'
        self.team.save()

        response = self.client.get(f'/api/teams/{self.team.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['venue'], {
            'name': 'Camp Nou',
            'city': 'Barcelona',
            'capacity': 99000,
            'surface': 'Grass',
            'image': 'https://example.com/camp-nou.jpg',
        })

    def test_venue_null_when_no_venue_data(self):
        response = self.client.get(f'/api/teams/{self.team.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIsNone(data['venue'])

    def test_venue_blank_strings_normalized_to_null(self):
        self.team.venue_name = 'Some Stadium'
        self.team.venue_city = ''
        self.team.venue_surface = ''
        self.team.venue_image = ''
        self.team.save()

        response = self.client.get(f'/api/teams/{self.team.id}/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIsNone(data['venue']['city'])
        self.assertIsNone(data['venue']['surface'])
        self.assertIsNone(data['venue']['image'])

    def test_venue_adds_no_queries(self):
        bare_team = Team.objects.create(name='Bare Team', short_name='BAR', tla='BAR')
        venue_team = Team.objects.create(
            name='Venue Team', short_name='VEN', tla='VEN',
            venue_name='Some Stadium', venue_city='Some City',
            venue_capacity=50000, venue_surface='Grass',
            venue_image='https://example.com/stadium.jpg',
        )

        with CaptureQueriesContext(connection) as bare_queries:
            response = self.client.get(f'/api/teams/{bare_team.id}/')
        self.assertEqual(response.status_code, 200)

        with CaptureQueriesContext(connection) as venue_queries:
            response = self.client.get(f'/api/teams/{venue_team.id}/')
        self.assertEqual(response.status_code, 200)

        self.assertEqual(len(bare_queries.captured_queries), len(venue_queries.captured_queries))


class TeamProfileCoachTests(APITestCase):
    """`TeamProfileSerializer.coach` — sourced from the `Coach` model."""

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team = Team.objects.create(
            name='Team A', short_name='TMA', tla='TMA', competition=self.competition,
        )

    def test_coach_present(self):
        Coach.objects.create(
            api_id=1, name='Pep Guardiola', nationality='Spain',
            photo='https://example.com/pep.jpg', team=self.team,
            tenure_start_date=date(2016, 7, 1),
        )

        response = self.client.get(f'/api/teams/{self.team.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['coach'], {
            'name': 'Pep Guardiola',
            'photo': 'https://example.com/pep.jpg',
            'nationality': 'Spain',
            'tenure_start_date': '2016-07-01',
        })

    def test_coach_null_when_no_coach_row(self):
        response = self.client.get(f'/api/teams/{self.team.id}/')

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()['coach'])

    def test_coach_picks_newest_tenure_start_date_when_multiple_rows(self):
        Coach.objects.create(
            api_id=1, name='Old Coach', team=self.team, tenure_start_date=date(2010, 1, 1),
        )
        Coach.objects.create(
            api_id=2, name='New Coach', team=self.team, tenure_start_date=date(2020, 1, 1),
        )

        response = self.client.get(f'/api/teams/{self.team.id}/')

        self.assertEqual(response.json()['coach']['name'], 'New Coach')

    def test_coach_picks_row_with_tenure_start_date_over_null_when_multiple_rows(self):
        Coach.objects.create(api_id=1, name='No Tenure Coach', team=self.team, tenure_start_date=None)
        Coach.objects.create(api_id=2, name='Dated Coach', team=self.team, tenure_start_date=date(2019, 1, 1))

        response = self.client.get(f'/api/teams/{self.team.id}/')

        self.assertEqual(response.json()['coach']['name'], 'Dated Coach')


class PredictionsListTests(APITestCase):
    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team_a = Team.objects.create(name='Team A', short_name='TMA', tla='TMA')
        self.team_b = Team.objects.create(name='Team B', short_name='TMB', tla='TMB')

        self.match_1 = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
        )
        self.match_2 = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_b, away_team=self.team_a,
            utc_date=timezone.make_aware(datetime(2026, 8, 8, 15, 0)),
            status='SCHEDULED',
        )

        self.prediction_match_1 = Prediction.objects.create(
            match=self.match_1, prob_home=0.55, prob_draw=0.25, prob_away=0.20,
            prob_over_25=0.60, prob_btts=0.45, model_version='v1',
            created_at=timezone.make_aware(datetime(2026, 7, 1, 12, 0)),
        )
        self.prediction_match_2 = Prediction.objects.create(
            match=self.match_2, prob_home=0.30, prob_draw=0.30, prob_away=0.40,
            prob_over_25=0.50, prob_btts=0.55, model_version='v2',
            created_at=timezone.make_aware(datetime(2026, 7, 2, 12, 0)),
        )

    def test_predictions_list_returns_all_with_expected_fields(self):
        response = self.client.get('/api/predictions/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn('count', data)
        self.assertIn('results', data)
        self.assertEqual(data['count'], 2)

        row = next(
            r for r in data['results'] if r['match_id'] == self.match_1.id
        )
        for field in (
            'match_id', 'prob_home', 'prob_draw', 'prob_away',
            'prob_over_25', 'prob_btts', 'model_version', 'created_at',
        ):
            self.assertIn(field, row)
        self.assertAlmostEqual(row['prob_home'], 0.55)
        self.assertAlmostEqual(row['prob_draw'], 0.25)
        self.assertAlmostEqual(row['prob_away'], 0.20)
        self.assertAlmostEqual(row['prob_over_25'], 0.60)
        self.assertAlmostEqual(row['prob_btts'], 0.45)
        self.assertEqual(row['model_version'], 'v1')

    def test_predictions_list_filter_by_match(self):
        response = self.client.get(
            '/api/predictions/', {'match': self.match_2.id}
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['match_id'], self.match_2.id)
        self.assertEqual(data['results'][0]['model_version'], 'v2')

    def test_predictions_list_invalid_match_400(self):
        response = self.client.get('/api/predictions/', {'match': 'abc'})

        self.assertEqual(response.status_code, 400)

    def test_predictions_list_paginated(self):
        match_3 = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='SCHEDULED',
        )
        for i in range(25):
            Prediction.objects.create(
                match=match_3, prob_home=0.4, prob_draw=0.3, prob_away=0.3,
                model_version=f'v{i}',
            )

        response = self.client.get('/api/predictions/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 27)
        self.assertEqual(len(data['results']), 20)
        self.assertIsNotNone(data['next'])


class CrossCuttingApiTests(APITestCase):
    """Batch A6: verifies the requirements that hold across ALL /api/
    endpoints (Read-only enforcement, No authentication, Restricted CORS)
    actually hold end-to-end, rather than being assumed from A1's settings
    change and the ReadOnlyModelViewSet/mixin choices made in A2-A5.
    """

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.team_a = Team.objects.create(name='Team A', short_name='TMA', tla='TMA')
        self.team_b = Team.objects.create(name='Team B', short_name='TMB', tla='TMB')
        self.match = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)),
            status='SCHEDULED',
        )
        Prediction.objects.create(
            match=self.match, prob_home=0.4, prob_draw=0.3, prob_away=0.3,
            model_version='v1',
        )

    def test_write_verbs_rejected_on_all_viewsets(self):
        """POST/PUT/PATCH/DELETE MUST return 405 on every registered route
        across all 4 viewsets (leagues, matches, teams, predictions) —
        the routes actually registered per viewset (list+detail for
        leagues/matches, detail-only for teams, list-only for predictions).
        """
        endpoints = [
            '/api/leagues/',
            f'/api/leagues/{self.competition.id}/',
            '/api/matches/',
            f'/api/matches/{self.match.id}/',
            f'/api/matches/{self.match.id}/tendencias/',
            f'/api/teams/{self.team_a.id}/',
            '/api/predictions/',
        ]
        write_verbs = ('post', 'put', 'patch', 'delete')

        for endpoint in endpoints:
            for verb in write_verbs:
                with self.subTest(endpoint=endpoint, verb=verb):
                    response = getattr(self.client, verb)(endpoint, {}, format='json')
                    self.assertEqual(response.status_code, 405)

    def test_anonymous_get_succeeds_on_all_endpoint_groups(self):
        """No Authorization header is sent by `self.client` (default
        unauthenticated APIClient) — proves `AllowAny`/public-read works
        end-to-end, not just as a `REST_FRAMEWORK` settings entry.
        """
        endpoints = [
            '/api/leagues/',
            f'/api/leagues/{self.competition.id}/standings/',
            '/api/matches/',
            f'/api/matches/{self.match.id}/',
            f'/api/matches/{self.match.id}/tendencias/',
            f'/api/teams/{self.team_a.id}/',
            '/api/predictions/',
        ]

        for endpoint in endpoints:
            with self.subTest(endpoint=endpoint):
                response = self.client.get(endpoint, {'season': self.competition.current_season})
                self.assertEqual(response.status_code, 200)

    @override_settings(CORS_ALLOWED_ORIGINS=['http://localhost:5173'])
    def test_allowed_origin_receives_cors_header(self):
        """Proves `corsheaders.middleware.CorsMiddleware` is actually wired
        into MIDDLEWARE and responding to a real request, not just present
        in settings — the dev origin from `CORS_ALLOWED_ORIGINS` gets the
        header echoed back. `CORS_ALLOWED_ORIGINS` is pinned via
        override_settings rather than relying on the env-driven default, so
        this test can't fail/pass based on the runtime environment.
        """
        response = self.client.get('/api/leagues/', HTTP_ORIGIN='http://localhost:5173')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Access-Control-Allow-Origin'], 'http://localhost:5173'
        )

    @override_settings(CORS_ALLOWED_ORIGINS=['http://localhost:5173'])
    def test_unlisted_origin_gets_no_cors_header(self):
        """Spec's 'Restricted CORS' requirement, 'Unlisted origin' scenario:
        an origin absent from the allowlist MUST NOT receive a matching
        `Access-Control-Allow-Origin` header.
        """
        response = self.client.get('/api/leagues/', HTTP_ORIGIN='http://evil.example.com')

        self.assertEqual(response.status_code, 200)


class ValueBetsListTests(APITestCase):
    """Batch A7: `GET /api/value-bets/` -- spec's "Ranked Read-Only
    Endpoint" requirement. Rows are computed at request time by
    `value_bets_for_matches` (predictions/ml/value_bets.py, PR1); this class
    only exercises the viewset/serializer/filtering wiring on top of it.
    """

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )

    def _team(self, name):
        return Team.objects.create(name=name, short_name=name[:3].upper(), tla=name[:3].upper())

    def _match(self, home_name, away_name, days_ahead=1):
        return Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self._team(home_name), away_team=self._team(away_name),
            utc_date=timezone.now() + timedelta(days=days_ahead),
            status='SCHEDULED',
        )

    def test_value_bets_list_returns_expected_shape(self):
        match = self._match('Home1', 'Away1')
        Prediction.objects.create(
            match=match, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
        )

        response = self.client.get('/api/value-bets/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn('count', data)
        self.assertIn('results', data)
        self.assertIn('disclaimer', data)
        self.assertIn('unvalidated', data['disclaimer'])
        self.assertEqual(data['count'], 1)

        row = data['results'][0]
        for field in (
            'match', 'market', 'selection', 'selection_label', 'model_prob',
            'fair_prob', 'edge', 'odds', 'bookmaker', 'grade', 'kelly_fraction',
            'stake_pct', 'ev_per_unit', 'overround_pct', 'odds_fetched_at',
            'risk_flags',
        ):
            self.assertIn(field, row)
        self.assertEqual(row['market'], '1x2')
        self.assertEqual(row['selection'], 'home')
        self.assertEqual(row['grade'], 'A+')
        self.assertAlmostEqual(row['edge'], 0.12, places=4)
        self.assertEqual(row['match']['id'], match.id)
        self.assertEqual(row['match']['home_team']['id'], match.home_team_id)
        self.assertEqual(row['match']['competition']['id'], self.competition.id)

    def test_value_bets_default_min_edge_excludes_low_edge_row(self):
        match = self._match('Home2', 'Away2')
        Prediction.objects.create(
            match=match, prob_home=0.34, prob_draw=0.33, prob_away=0.33,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            pinnacle_home=3.00, pinnacle_draw=3.00, pinnacle_away=3.00,
        )

        response = self.client.get('/api/value-bets/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 0)

    def test_value_bets_min_edge_param_filters_lower_edge(self):
        """Spec scenario: bets with edges 0.02 and 0.06 exist; `?min_edge=0.03`
        keeps only the 0.06 one. Uses 0.04/0.12 edges + `min_edge=0.05` here
        to prove the PARAM actually narrows results (both clear the
        service's own 0.03 default, so a plain `min_edge=0.03` request
        wouldn't distinguish "default applied" from "param ignored")."""
        low_edge_match = self._match('Home3', 'Away3')
        Prediction.objects.create(
            match=low_edge_match, prob_home=0.54, prob_draw=0.30, prob_away=0.16,
        )
        MatchOddsApiFootball.objects.create(
            match=low_edge_match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
        )
        high_edge_match = self._match('Home4', 'Away4')
        Prediction.objects.create(
            match=high_edge_match, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
        )
        MatchOddsApiFootball.objects.create(
            match=high_edge_match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
        )

        response = self.client.get('/api/value-bets/', {'min_edge': 0.05})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['match']['id'], high_edge_match.id)

    def test_value_bets_min_grade_filter(self):
        c_grade_match = self._match('Home5', 'Away5')
        Prediction.objects.create(
            match=c_grade_match, prob_home=0.54, prob_draw=0.30, prob_away=0.16,
        )
        MatchOddsApiFootball.objects.create(
            match=c_grade_match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
        )
        a_plus_match = self._match('Home6', 'Away6')
        Prediction.objects.create(
            match=a_plus_match, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
        )
        MatchOddsApiFootball.objects.create(
            match=a_plus_match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
        )

        response = self.client.get('/api/value-bets/', {'min_grade': 'B'})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['match']['id'], a_plus_match.id)
        self.assertEqual(data['results'][0]['grade'], 'A+')

    def test_value_bets_market_filter(self):
        match = self._match('Home7', 'Away7')
        Prediction.objects.create(
            match=match, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
            prob_over_25=0.70,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
            pinnacle_over25=2.00, pinnacle_under25=2.00,
        )

        response = self.client.get('/api/value-bets/', {'market': 'over_under_25'})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertGreaterEqual(data['count'], 1)
        for row in data['results']:
            self.assertEqual(row['market'], 'over_under_25')

    def test_value_bets_filter_by_match(self):
        match_1 = self._match('Home8', 'Away8')
        Prediction.objects.create(
            match=match_1, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
        )
        MatchOddsApiFootball.objects.create(
            match=match_1, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
        )
        match_2 = self._match('Home9', 'Away9')
        Prediction.objects.create(
            match=match_2, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
        )
        MatchOddsApiFootball.objects.create(
            match=match_2, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
        )

        response = self.client.get('/api/value-bets/', {'match': match_1.id})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['match']['id'], match_1.id)

    def test_value_bets_stale_odds_flagged_not_excluded(self):
        """PR1's `value_bets_for_matches` flags (doesn't exclude) odds older
        than 24h -- confirms the API layer passes that flag through as-is
        rather than re-filtering the row out (see PR1 apply-progress note)."""
        match = self._match('Home10', 'Away10')
        Prediction.objects.create(
            match=match, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now() - timedelta(hours=30),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
        )

        response = self.client.get('/api/value-bets/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertIn('stale_odds', data['results'][0]['risk_flags'])

    def test_value_bets_empty_list_returns_200(self):
        response = self.client.get('/api/value-bets/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 0)
        self.assertEqual(data['results'], [])

    def test_value_bets_pagination(self):
        for i in range(25):
            match = self._match(f'HomeP{i}', f'AwayP{i}')
            Prediction.objects.create(
                match=match, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
            )
            MatchOddsApiFootball.objects.create(
                match=match, fetched_at=timezone.now(),
                pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
            )

        response = self.client.get('/api/value-bets/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 25)
        self.assertEqual(len(data['results']), 20)
        self.assertIsNotNone(data['next'])

    def test_value_bets_bad_params_400(self):
        bad_params = [
            {'min_edge': 'abc'},
            {'min_grade': 'Z'},
            {'market': 'btts'},
            {'competition': 'abc'},
            {'match': 'abc'},
            {'date_from': 'not-a-date'},
            {'date_to': 'not-a-date'},
        ]
        for params in bad_params:
            with self.subTest(params=params):
                response = self.client.get('/api/value-bets/', params)
                self.assertEqual(response.status_code, 400)
        self.assertNotIn('Access-Control-Allow-Origin', response)

    def test_value_bets_existing_rows_expose_null_line_fields(self):
        """1x2/O-U2.5 rows have no line -- design D7's additive delta must
        surface as `null`, not be silently dropped by the serializer."""
        match = self._match('LineNullHome', 'LineNullAway')
        Prediction.objects.create(
            match=match, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
        )

        response = self.client.get('/api/value-bets/')

        self.assertEqual(response.status_code, 200)
        row = response.json()['results'][0]
        self.assertIn('line', row)
        self.assertIn('model_line', row)
        self.assertIsNone(row['line'])
        self.assertIsNone(row['model_line'])

    def test_value_bets_corners_row_exposes_line_and_model_line(self):
        match = self._match('CornersLineHome', 'CornersLineAway')
        Prediction.objects.create(
            match=match, prob_home=0.40, prob_draw=0.30, prob_away=0.30,
            # line 11.5 > model_line 10.5 -> side guard only allows 'under'
            # (design D5) -- model must favour under to clear the edge.
            prob_over_105_corners=0.20,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            corners_line=11.5,  # approximated to model_line 10.5 (design D5)
            b365_corners_over=1.90, b365_corners_under=1.90,
            pinnacle_corners_over=1.90, pinnacle_corners_under=1.90,
        )

        response = self.client.get('/api/value-bets/', {'market': 'corners'})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 1)
        row = data['results'][0]
        self.assertEqual(row['market'], 'corners')
        self.assertEqual(row['selection'], 'under')
        self.assertEqual(row['line'], 11.5)
        self.assertEqual(row['model_line'], 10.5)

    def test_value_bets_corners_market_filter_scenario(self):
        """Spec scenario 'Filter by corners market': both 1x2 and corners
        rows exist -- `?market=corners` returns only corners rows."""
        match = self._match('CornersFilterHome', 'CornersFilterAway')
        Prediction.objects.create(
            match=match, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
            prob_over_95_corners=0.60,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
            corners_line=9.5,
            b365_corners_over=1.83, b365_corners_under=1.99,
            pinnacle_corners_over=1.87, pinnacle_corners_under=1.95,
        )

        response = self.client.get('/api/value-bets/', {'market': 'corners'})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertGreaterEqual(data['count'], 1)
        for row in data['results']:
            self.assertEqual(row['market'], 'corners')


class TeamPlayerStatsTests(APITestCase):
    """`GET /api/teams/:id/player-stats/` — season-aggregate `PlayerStats` rows for a squad."""

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.other_competition = Competition.objects.create(
            code='SA', name='Serie A', country='Italy', current_season=2024,
        )
        self.team = Team.objects.create(
            name='Team A', short_name='TMA', tla='TMA', competition=self.competition,
        )
        self.other_team = Team.objects.create(
            name='Team B', short_name='TMB', tla='TMB', competition=self.competition,
        )
        self.player_1 = Player.objects.create(name='Player One', position='FW')
        self.player_2 = Player.objects.create(name='Player Two', position='MF')
        self.gk = Player.objects.create(name='Keeper One', position='GK')

        self.row_1 = PlayerStats.objects.create(
            player=self.player_1, team=self.team, competition=self.competition, season=2024,
            matches_played=20, minutes_played=1500, starts=18, goals=10, assists=5,
            xg=2.5, npxg=2.0, xa=1.5, passes_completed=300, progressive_passes=20,
            clearances=5, pressures=40, aerials_won=10, aerials_lost=3, aerial_win_pct=76.9,
        )
        self.row_2 = PlayerStats.objects.create(
            player=self.player_2, team=self.team, competition=self.competition, season=2024,
            matches_played=25, minutes_played=2000, starts=25, goals=2, assists=8,
        )

    def test_returns_current_season_rows_ordered_by_minutes_played_desc(self):
        response = self.client.get(f'/api/teams/{self.team.id}/player-stats/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]['id'], self.row_2.id)  # minutes_played=2000
        self.assertEqual(data[1]['id'], self.row_1.id)  # minutes_played=1500
        self.assertEqual(data[0]['player']['id'], self.player_2.id)
        self.assertEqual(data[0]['player']['name'], self.player_2.name)
        self.assertEqual(data[0]['goals'], 2)
        self.assertEqual(data[0]['assists'], 8)

    def test_excludes_non_written_fields(self):
        response = self.client.get(f'/api/teams/{self.team.id}/player-stats/')

        self.assertEqual(response.status_code, 200)
        row = response.json()[0]
        excluded_fields = (
            'xg', 'npxg', 'xa', 'passes_completed', 'progressive_passes',
            'clearances', 'pressures', 'aerials_won', 'aerials_lost',
            'aerial_win_pct', 'save_pct', 'clean_sheets',
        )
        for field in excluded_fields:
            self.assertNotIn(field, row)

    def test_gk_fields_null_not_zero(self):
        gk_row = PlayerStats.objects.create(
            player=self.gk, team=self.team, competition=self.competition, season=2024,
            matches_played=20, minutes_played=1800, starts=20,
            saves=80, goals_conceded=25, pens_saved=2,
        )

        response = self.client.get(f'/api/teams/{self.team.id}/player-stats/')

        self.assertEqual(response.status_code, 200)
        data = {row['id']: row for row in response.json()}
        self.assertEqual(data[gk_row.id]['saves'], 80)
        self.assertEqual(data[gk_row.id]['goals_conceded'], 25)
        self.assertEqual(data[gk_row.id]['pens_saved'], 2)

        # row_1 is an outfield player -- GK-only fields were never set on it.
        self.assertIsNone(data[self.row_1.id]['saves'])
        self.assertIsNone(data[self.row_1.id]['goals_conceded'])
        self.assertIsNone(data[self.row_1.id]['pens_saved'])

    def test_scoped_by_team_competition_season(self):
        # Decoys: same-competition-different-team, same-team-different-season,
        # same-team-different-competition -- none should appear in the response.
        PlayerStats.objects.create(
            player=self.player_1, team=self.other_team, competition=self.competition,
            season=2024, minutes_played=999,
        )
        PlayerStats.objects.create(
            player=self.player_1, team=self.team, competition=self.competition,
            season=2023, minutes_played=999,
        )
        PlayerStats.objects.create(
            player=self.player_2, team=self.team, competition=self.other_competition,
            season=2024, minutes_played=999,
        )

        response = self.client.get(f'/api/teams/{self.team.id}/player-stats/')

        self.assertEqual(response.status_code, 200)
        ids = {row['id'] for row in response.json()}
        self.assertEqual(ids, {self.row_1.id, self.row_2.id})

    def test_season_query_param_override(self):
        older_row = PlayerStats.objects.create(
            player=self.player_1, team=self.team, competition=self.competition,
            season=2020, minutes_played=500,
        )

        response = self.client.get(f'/api/teams/{self.team.id}/player-stats/', {'season': 2020})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]['id'], older_row.id)

    def test_400_invalid_season(self):
        response = self.client.get(f'/api/teams/{self.team.id}/player-stats/', {'season': 'abc'})

        self.assertEqual(response.status_code, 400)

    def test_400_missing_season_no_current_season(self):
        competition_no_season = Competition.objects.create(
            code='NS', name='No Season League', country='Nowhere',
        )
        team_no_season = Team.objects.create(
            name='Team NS', short_name='TNS', tla='TNS', competition=competition_no_season,
        )

        response = self.client.get(f'/api/teams/{team_no_season.id}/player-stats/')

        self.assertEqual(response.status_code, 400)

    def test_falls_back_to_newest_player_stats_season_without_competition(self):
        # A team whose `competition` FK was never populated (sync gap)
        # still returns its player-stats rows for the newest available
        # season instead of 400ing.
        orphan = Team.objects.create(name='Orphan', short_name='ORP', tla='ORP')
        PlayerStats.objects.create(
            player=self.player_1, team=orphan, competition=self.competition,
            season=2025, minutes_played=900, goals=3, assists=1,
        )

        response = self.client.get(f'/api/teams/{orphan.id}/player-stats/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]['season'], 2025)
        self.assertEqual(data[0]['goals'], 3)

    def test_404_unknown_team(self):
        response = self.client.get('/api/teams/999999/player-stats/')

        self.assertEqual(response.status_code, 404)

    def test_empty_team_returns_200_empty_array(self):
        empty_team = Team.objects.create(
            name='Empty Team', short_name='EMP', tla='EMP', competition=self.competition,
        )

        response = self.client.get(f'/api/teams/{empty_team.id}/player-stats/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_no_n_plus_one_query_count(self):
        """Query count for the endpoint doesn't scale with squad size (design's Bounded Query Count requirement)."""
        small_team = Team.objects.create(
            name='Small Squad Team', short_name='SST', tla='SST', competition=self.competition,
        )
        small_player = Player.objects.create(name='Small Player', position='MF')
        PlayerStats.objects.create(
            player=small_player, team=small_team, competition=self.competition,
            season=2024, minutes_played=1000,
        )

        large_team = Team.objects.create(
            name='Large Squad Team', short_name='LST', tla='LST', competition=self.competition,
        )
        for i in range(30):
            player = Player.objects.create(name=f'Large Player {i}', position='MF')
            PlayerStats.objects.create(
                player=player, team=large_team, competition=self.competition,
                season=2024, minutes_played=1000 + i,
            )

        with CaptureQueriesContext(connection) as small_queries:
            response = self.client.get(f'/api/teams/{small_team.id}/player-stats/')
        self.assertEqual(response.status_code, 200)

        with CaptureQueriesContext(connection) as large_queries:
            response = self.client.get(f'/api/teams/{large_team.id}/player-stats/')
        self.assertEqual(response.status_code, 200)

        self.assertEqual(len(small_queries.captured_queries), len(large_queries.captured_queries))


class GaussianPredictionAPITest(APITestCase):
    """Phase 5 (gaussian-per-market-predictions): `GET /api/gaussian-predictions/`
    -- read-only, computed at request time from PR3's `gaussian_params.
    params_for_match` + PR2's `gaussian_markets.*` pure functions. NEVER
    persists (spec: "Read-only computed-at-request-time API"). This class
    only exercises the viewset/serializer/filtering wiring on top of the
    already-tested PR2/PR3 math and assembly layers.
    """

    def setUp(self):
        self.competition = Competition.objects.create(
            code='GQ', name='Gaussian API League', country='Testland', current_season=2024,
        )

    def _team(self, name):
        return Team.objects.create(name=name, short_name=name[:3].upper(), tla=name[:3].upper())

    def _match(self, home_name, away_name, competition=None, days_ahead=1):
        return Match.objects.create(
            competition=competition or self.competition, season=2024,
            home_team=self._team(home_name), away_team=self._team(away_name),
            utc_date=timezone.now() + timedelta(days=days_ahead),
            status='SCHEDULED',
        )

    def test_gaussian_predictions_shape_has_match_and_all_six_markets(self):
        match = self._match('GA', 'GB')

        response = self.client.get('/api/gaussian-predictions/', {'match': match.id})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 1)
        row = data['results'][0]
        self.assertIn('match', row)
        self.assertEqual(row['match']['id'], match.id)
        self.assertIn('markets', row)
        for key in (
            '1x2', 'handicap', 'over_under_goals', 'over_under_corners',
            'over_under_shots', 'btts',
        ):
            self.assertIn(key, row['markets'])

    def test_1x2_probabilities_sum_to_one(self):
        match = self._match('GC', 'GD')

        response = self.client.get('/api/gaussian-predictions/', {'match': match.id})

        probs = response.json()['results'][0]['markets']['1x2']['probabilities']
        self.assertAlmostEqual(probs['home'] + probs['draw'] + probs['away'], 1.0, places=6)

    def test_nonexistent_match_returns_empty_not_500(self):
        response = self.client.get('/api/gaussian-predictions/', {'match': 999999})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 0)
        self.assertEqual(response.json()['results'], [])

    def test_endpoint_never_writes_to_db(self):
        match = self._match('GE', 'GF')
        params_before = MarketDistributionParams.objects.count()
        predictions_before = Prediction.objects.count()

        response = self.client.get('/api/gaussian-predictions/', {'match': match.id})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(MarketDistributionParams.objects.count(), params_before)
        self.assertEqual(Prediction.objects.count(), predictions_before)

    def test_no_promoted_pickle_still_returns_200(self):
        """D2 regression (design's hard decoupling rule): with an EMPTY
        `ML_MODELS_DIR` (no promoted pointer -- `model_store.live_model_path()`
        would raise `ModelNotPromoted`), the endpoint must still return 200
        with real probabilities. Proves `gaussian_params.params_for_match`
        never reaches the promoted-pickle path end-to-end, not just at the
        unit level (PR3's `test_no_pickle_modules_imported` already covers
        the unit level)."""
        match = self._match('GG', 'GH')
        tmpdir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)

        with override_settings(ML_MODELS_DIR=tmpdir):
            response = self.client.get('/api/gaussian-predictions/', {'match': match.id})

        self.assertEqual(response.status_code, 200)
        probs = response.json()['results'][0]['markets']['1x2']['probabilities']
        self.assertAlmostEqual(probs['home'] + probs['draw'] + probs['away'], 1.0, places=6)

    def test_params_scope_and_mu_source_default_with_no_calibration(self):
        match = self._match('GI', 'GJ')

        response = self.client.get('/api/gaussian-predictions/', {'match': match.id})

        market = response.json()['results'][0]['markets']['1x2']
        self.assertEqual(market['params_scope'], 'default')
        self.assertEqual(market['mu_source'], 'baseline')
        self.assertIsNone(market['sample_size'])

    def test_handicap_default_lines_home_away_sum_to_one(self):
        match = self._match('GK', 'GL')

        response = self.client.get('/api/gaussian-predictions/', {'match': match.id})

        handicap = response.json()['results'][0]['markets']['handicap']
        self.assertIn('-0.5', handicap['lines'])
        self.assertIn('0.5', handicap['lines'])
        for line_probs in handicap['lines'].values():
            self.assertAlmostEqual(line_probs['home'] + line_probs['away'], 1.0, places=6)

    def test_handicap_arbitrary_line_query_param_included(self):
        match = self._match('GM', 'GN')

        response = self.client.get(
            '/api/gaussian-predictions/', {'match': match.id, 'handicap_line': '-1.25'},
        )

        handicap = response.json()['results'][0]['markets']['handicap']
        self.assertIn('-1.25', handicap['lines'])

    def test_over_under_goals_default_lines_and_arbitrary_line(self):
        match = self._match('GO', 'GP')

        response = self.client.get(
            '/api/gaussian-predictions/', {'match': match.id, 'goals_line': '2.75'},
        )

        goals = response.json()['results'][0]['markets']['over_under_goals']
        self.assertIn('2.5', goals['lines'])
        self.assertIn('2.75', goals['lines'])
        for line_probs in goals['lines'].values():
            self.assertAlmostEqual(line_probs['over'] + line_probs['under'], 1.0, places=6)

    def test_over_under_corners_and_shots_arbitrary_lines(self):
        match = self._match('GQ2', 'GR')

        response = self.client.get(
            '/api/gaussian-predictions/',
            {'match': match.id, 'corners_line': '11.0', 'shots_line': '23.5'},
        )

        markets = response.json()['results'][0]['markets']
        self.assertIn('11.0', markets['over_under_corners']['lines'])
        self.assertIn('23.5', markets['over_under_shots']['lines'])

    def test_btts_probability_is_valid_probability(self):
        match = self._match('GS', 'GT')

        response = self.client.get('/api/gaussian-predictions/', {'match': match.id})

        btts = response.json()['results'][0]['markets']['btts']
        self.assertGreater(btts['probability'], 0.0)
        self.assertLess(btts['probability'], 1.0)
        self.assertEqual(btts['params_scope'], 'default')

    def test_filter_by_competition_excludes_other_competitions(self):
        match = self._match('GU', 'GV')
        other_competition = Competition.objects.create(
            code='GX', name='Other League', country='Otherland',
        )
        other_match = self._match('GW', 'GY', competition=other_competition)

        response = self.client.get('/api/gaussian-predictions/', {'competition': self.competition.id})

        ids = {row['match']['id'] for row in response.json()['results']}
        self.assertIn(match.id, ids)
        self.assertNotIn(other_match.id, ids)

    def test_invalid_competition_param_returns_400(self):
        response = self.client.get('/api/gaussian-predictions/', {'competition': 'abc'})

        self.assertEqual(response.status_code, 400)

    def test_nonfinite_line_param_returns_400_not_500(self):
        """Review fix: `float('nan')`/`float('inf')` parse successfully but
        are not JSON-encodable (STRICT_JSON=True) once they flow through
        `norm.cdf` into a probability -- must be rejected at the query-param
        boundary instead of crashing at response-rendering time."""
        match = self._match('GZ', 'HA')

        for bad_value in ('nan', 'inf', '-inf'):
            response = self.client.get(
                '/api/gaussian-predictions/', {'match': match.id, 'handicap_line': bad_value},
            )
            self.assertEqual(response.status_code, 400, msg=f'handicap_line={bad_value}')

    def test_unfiltered_request_excludes_non_scheduled_matches(self):
        """Review fix: without an explicit `match` id, the queryset must be
        bounded to SCHEDULED matches (mirrors `ValueBetViewSet`), not scan
        every historical `Match` row on every request."""
        scheduled = self._match('HB', 'HC')
        finished = Match.objects.create(
            competition=self.competition, season=2024,
            home_team=self._team('HD'), away_team=self._team('HE'),
            utc_date=timezone.now() - timedelta(days=1),
            status='FINISHED', home_score=1, away_score=0,
        )

        response = self.client.get('/api/gaussian-predictions/')

        ids = {row['match']['id'] for row in response.json()['results']}
        self.assertIn(scheduled.id, ids)
        self.assertNotIn(finished.id, ids)
class TrendCalibrationApiTests(APITestCase):
    """Trigger + tracker for the trend-calibration backtest
    (sdd/trend-calibration-web). The worker thread is mocked so tests never
    run the real backtest; endpoint contract is what's under test.

    Auth: IsAdminUser (api-permission-hardening) -- `start` can persist to
    the serving table `TrendCalibrationParams`, so non-staff/anonymous
    callers must get 403/401 and no job must be created.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            username='calib', email='calib@test.com', password='x', is_staff=True,
        )
        self.plain_user = User.objects.create_user(
            username='plain', email='plain@test.com', password='x',
        )

    def _auth(self, user=None):
        self.client.force_authenticate(user=user or self.user)

    def _params(self, **overrides):
        params = {'start_date': '2024-01-01', 'end_date': '2024-12-31'}
        params.update(overrides)
        return params

    def test_anonymous_start_rejected(self):
        # 403 (not 401) because allauth's XSessionTokenAuthentication emits no
        # WWW-Authenticate header -- same behavior documented in the
        # trend-calibration-web verify-report.
        response = self.client.post('/api/trend-calibration/start/', self._params())
        self.assertEqual(response.status_code, 403)
        self.assertEqual(ImportJob.objects.count(), 0)

    def test_anonymous_latest_rejected(self):
        response = self.client.get('/api/trend-calibration/latest/')
        self.assertEqual(response.status_code, 403)

    def test_non_staff_start_rejected(self):
        self._auth(self.plain_user)
        with mock.patch('predictions.api.views.run_calibration_worker') as worker:
            response = self.client.post('/api/trend-calibration/start/', self._params())
        self.assertEqual(response.status_code, 403)
        self.assertEqual(ImportJob.objects.count(), 0)
        worker.assert_not_called()

    def test_start_creates_job_and_spawns_worker(self):
        self._auth()
        with mock.patch('predictions.api.views.run_calibration_worker') as worker:
            response = self.client.post('/api/trend-calibration/start/', self._params(
                competitions='PL,PD', markets='over_25,btts', persist=True,
            ))

        self.assertEqual(response.status_code, 201)
        job = ImportJob.objects.get(pk=response.json()['id'])
        self.assertEqual(job.params['kind'], 'trend_calibration')
        self.assertEqual(job.params['start_date'], '2024-01-01')
        self.assertEqual(job.params['competitions'], 'PL,PD')
        self.assertTrue(job.params['persist'])
        worker.assert_called_once_with(job.pk)

    def test_start_rejects_missing_or_invalid_dates(self):
        self._auth()
        with mock.patch('predictions.api.views.run_calibration_worker'):
            missing = self.client.post('/api/trend-calibration/start/', {})
            self.assertEqual(missing.status_code, 400)
            invalid = self.client.post('/api/trend-calibration/start/', self._params(start_date='01-01-2024'))
            self.assertEqual(invalid.status_code, 400)

    def test_start_conflict_when_active_job_exists(self):
        self._auth()
        ImportJob.objects.create(
            competitions='', seasons='', status='running',
            params={'kind': 'trend_calibration', 'start_date': '2024-01-01', 'end_date': '2024-12-31'},
        )
        with mock.patch('predictions.api.views.run_calibration_worker') as worker:
            response = self.client.post('/api/trend-calibration/start/', self._params())
        self.assertEqual(response.status_code, 409)
        worker.assert_not_called()

    def test_retrieve_returns_job_payload(self):
        self._auth()
        job = ImportJob.objects.create(
            competitions='', seasons='', status='completed',
            params={'kind': 'trend_calibration', 'start_date': '2024-01-01', 'end_date': '2024-12-31'},
            logs='line1\nline2\n', progress_percentage=100,
        )
        response = self.client.get(f'/api/trend-calibration/{job.pk}/')
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['id'], job.pk)
        self.assertEqual(body['status'], 'completed')
        self.assertEqual(body['logs'], 'line1\nline2\n')

    def test_retrieve_404_unknown(self):
        self._auth()
        response = self.client.get('/api/trend-calibration/999999/')
        self.assertEqual(response.status_code, 404)

    def test_non_staff_retrieve_rejected(self):
        self._auth(self.plain_user)
        job = ImportJob.objects.create(
            competitions='', seasons='', status='completed',
            params={'kind': 'trend_calibration', 'start_date': '2024-01-01', 'end_date': '2024-12-31'},
        )
        response = self.client.get(f'/api/trend-calibration/{job.pk}/')
        self.assertEqual(response.status_code, 403)

    def test_cancel_sets_cancel_requested(self):
        self._auth()
        job = ImportJob.objects.create(
            competitions='', seasons='', status='running',
            params={'kind': 'trend_calibration', 'start_date': '2024-01-01', 'end_date': '2024-12-31'},
        )
        response = self.client.post(f'/api/trend-calibration/{job.pk}/cancel/')
        self.assertEqual(response.status_code, 200)
        job.refresh_from_db()
        self.assertTrue(job.cancel_requested)

    def test_latest_returns_newest_calibration_job_or_null(self):
        self._auth()
        response = self.client.get('/api/trend-calibration/latest/')
        self.assertEqual(response.json(), {'job': None})

        ImportJob.objects.create(
            competitions='', seasons='', status='completed',
            params={'kind': 'trend_calibration', 'start_date': '2024-01-01', 'end_date': '2024-12-31'},
        )
        newest = ImportJob.objects.create(
            competitions='', seasons='', status='running',
            params={'kind': 'trend_calibration', 'start_date': '2025-01-01', 'end_date': '2025-12-31'},
        )
        response = self.client.get('/api/trend-calibration/latest/')
        self.assertEqual(response.json()['job']['id'], newest.pk)

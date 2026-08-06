"""
Tests for apifootball-base-restructure PR1: schema changes (multi-source id
fields on Match/Team, ApiFootballSyncState checkpoint model) and the
pre-wipe backup mechanism in reset_database.py.
"""

import contextlib
import json
import os
import re
import tempfile
from datetime import datetime, timedelta
from io import StringIO
from unittest import mock
from urllib.parse import unquote

from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

import unittest

from predictions.api_football import APIFootball, DailyQuotaExhausted, RateBudget
from predictions.models import (
    ApiFootballSyncState, Bet, Coach, Competition, ForecastProbability, ForecastScoreRun,
    ForecastSnapshot, ImportJob, Match, MatchInjury, MatchOddsApiFootball,
    MatchPlayerStats, Player, Prediction, Team, TeamStats,
)
from predictions.sofascore_api import SofascoreAPI


class CalculateStatsCommandTest(TestCase):
    """`calculate_stats` no longer computes head-to-head -- `run_headtohead`
    (sync_apifootball.py) is the sole `HeadToHead` writer now that the
    duplicate/inferior `calculate_head_to_head` command is deleted.
    """

    @mock.patch('predictions.management.commands.calculate_stats.call_command')
    def test_only_calls_calculate_team_stats(self, mock_call_command):
        call_command('calculate_stats')

        called_commands = [call.args[0] for call in mock_call_command.call_args_list]
        self.assertEqual(called_commands, ['calculate_team_stats'])

    def test_skip_h2h_argument_no_longer_exists(self):
        with self.assertRaises(CommandError):
            call_command('calculate_stats', '--skip-h2h')

    def test_calculate_team_stats_computes_xg_fields(self):
        competition = Competition.objects.create(
            code='PL', name='Premier League', country='England',
        )
        team_a = Team.objects.create(name='Team A', short_name='TMA', tla='TMA')
        team_b = Team.objects.create(name='Team B', short_name='TMB', tla='TMB')
        for i in range(2):
            Match.objects.create(
                competition=competition, season=2024,
                home_team=team_a, away_team=team_b,
                utc_date=timezone.make_aware(datetime(2026, 1, i + 1, 15, 0)),
                status='FINISHED', home_score=2, away_score=1,
                xg_home=1.5, xg_away=0.8,
            )

        call_command('calculate_team_stats', '--competitions', 'PL', '--seasons', '2024')

        stats = TeamStats.objects.get(team=team_a, competition=competition, season=2024)
        self.assertEqual(stats.matches_played, 2)
        self.assertAlmostEqual(stats.total_xg_for, 3.0)
        self.assertAlmostEqual(stats.total_xg_against, 1.6)
        self.assertAlmostEqual(stats.avg_xg_for, 1.5)
        self.assertAlmostEqual(stats.avg_xg_against, 0.8)
        self.assertAlmostEqual(stats.xg_overperformance, 0.5)

    def test_calculate_team_stats_computes_corners(self):
        competition = Competition.objects.create(
            code='PL', name='Premier League', country='England',
        )
        team_a = Team.objects.create(name='Team A', short_name='TMA', tla='TMA')
        team_b = Team.objects.create(name='Team B', short_name='TMB', tla='TMB')
        for i in range(2):
            Match.objects.create(
                competition=competition, season=2024,
                home_team=team_a, away_team=team_b,
                utc_date=timezone.make_aware(datetime(2026, 1, i + 1, 15, 0)),
                status='FINISHED', home_score=2, away_score=1,
                corners_home=6, corners_away=4,
            )

        call_command('calculate_team_stats', '--competitions', 'PL', '--seasons', '2024')

        stats = TeamStats.objects.get(team=team_a, competition=competition, season=2024)
        self.assertEqual(stats.total_corners_for, 12)
        self.assertEqual(stats.total_corners_against, 8)
        self.assertAlmostEqual(stats.avg_corners_for, 6.0)
        self.assertAlmostEqual(stats.avg_corners_against, 4.0)


class MatchSofascoreEventIdFieldTest(TestCase):
    """Match.sofascore_event_id: nullable, unique, indexed cross-source id."""

    def test_field_exists_with_expected_constraints(self):
        field = Match._meta.get_field('sofascore_event_id')
        self.assertEqual(field.get_internal_type(), 'IntegerField')
        self.assertTrue(field.null)
        self.assertTrue(field.blank)
        self.assertTrue(field.unique)
        self.assertTrue(field.db_index)


class MatchStatsSyncedAtFieldTest(TestCase):
    """Match.stats_synced_at: nullable detail-complete sentinel."""

    def test_field_exists_with_expected_constraints(self):
        field = Match._meta.get_field('stats_synced_at')
        self.assertEqual(field.get_internal_type(), 'DateTimeField')
        self.assertTrue(field.null)
        self.assertTrue(field.blank)


class MatchEventsLineupsFieldsTest(TestCase):
    """Match.events_data/Match.lineups_data (task 4.11, PR4b): nullable
    JSONFields storing the raw per-fixture events/lineups payloads from
    API-Football (design ADR-4/design risk note: "a new nullable JSONField
    on Match rather than new tables"). Closes the gap between
    stats_synced_at's original docstring ("estadisticas detalladas
    stats/eventos/lineups") and PR4a's statistics-only scope."""

    def test_events_data_field_exists_and_is_nullable(self):
        field = Match._meta.get_field('events_data')
        self.assertEqual(field.get_internal_type(), 'JSONField')
        self.assertTrue(field.null)
        self.assertTrue(field.blank)

    def test_lineups_data_field_exists_and_is_nullable(self):
        field = Match._meta.get_field('lineups_data')
        self.assertEqual(field.get_internal_type(), 'JSONField')
        self.assertTrue(field.null)
        self.assertTrue(field.blank)

    def test_can_persist_and_reload_events_and_lineups_payloads(self):
        competition = Competition.objects.create(code='PL', name='Premier League', country='England')
        home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        match = Match.objects.create(
            api_id=555, competition=competition, season=2024,
            home_team=home, away_team=away, status='FINISHED',
            utc_date=timezone.now(),
            events_data=[{'type': 'Goal', 'time': {'elapsed': 10}}],
            lineups_data=[{'team': {'name': 'Home'}, 'formation': '4-3-3'}],
        )
        match.refresh_from_db()
        self.assertEqual(match.events_data, [{'type': 'Goal', 'time': {'elapsed': 10}}])
        self.assertEqual(match.lineups_data, [{'team': {'name': 'Home'}, 'formation': '4-3-3'}])


class TeamSofascoreIdFieldTest(TestCase):
    """Team.sofascore_id: nullable, unique, indexed cross-source id."""

    def test_field_exists_with_expected_constraints(self):
        field = Team._meta.get_field('sofascore_id')
        self.assertEqual(field.get_internal_type(), 'IntegerField')
        self.assertTrue(field.null)
        self.assertTrue(field.blank)
        self.assertTrue(field.unique)
        self.assertTrue(field.db_index)


class MatchApiIdStillUniqueTest(TestCase):
    """
    Decision (tasks obs #244): unique=True applies to sofascore_event_id,
    sofascore_id AND api_id. Match.api_id / Team.api_id were already
    unique=True/db_index=True before this change (task 1.4); lock that in
    explicitly, including db_index (verify-report WARNING-2: the original
    test asserted unique/null but omitted db_index).
    """

    def test_match_api_id_unique(self):
        field = Match._meta.get_field('api_id')
        self.assertTrue(field.unique)
        self.assertTrue(field.null)
        self.assertTrue(field.db_index)

    def test_team_api_id_unique(self):
        field = Team._meta.get_field('api_id')
        self.assertTrue(field.unique)
        self.assertTrue(field.null)
        self.assertTrue(field.db_index)


class NullSafeUniquenessTest(TestCase):
    """
    Core behavior the tasks decision relies on: unique=True + null=True must
    allow MULTIPLE rows with sofascore_event_id=None / sofascore_id=None
    without violating the unique constraint (standard SQL/Django semantics:
    NULL is never equal to NULL for uniqueness purposes).
    """

    def setUp(self):
        self.competition = Competition.objects.create(
            api_id=1, name='Premier League', code='PL', country='England'
        )
        self.team_a = Team.objects.create(name='Team A', short_name='TMA', tla='TMA')
        self.team_b = Team.objects.create(name='Team B', short_name='TMB', tla='TMB')
        self.team_c = Team.objects.create(name='Team C', short_name='TMC', tla='TMC')
        self.team_d = Team.objects.create(name='Team D', short_name='TMD', tla='TMD')

    def test_multiple_matches_with_null_sofascore_event_id_allowed(self):
        match1 = Match.objects.create(
            competition=self.competition,
            season=2024,
            home_team=self.team_a,
            away_team=self.team_b,
            utc_date=timezone.now(),
            sofascore_event_id=None,
        )
        match2 = Match.objects.create(
            competition=self.competition,
            season=2024,
            home_team=self.team_c,
            away_team=self.team_d,
            utc_date=timezone.now() + timedelta(days=1),
            sofascore_event_id=None,
        )
        self.assertIsNone(match1.sofascore_event_id)
        self.assertIsNone(match2.sofascore_event_id)
        self.assertEqual(Match.objects.filter(sofascore_event_id__isnull=True).count(), 2)

    def test_multiple_teams_with_null_sofascore_id_allowed(self):
        # team_a..team_d created in setUp already have sofascore_id=None (default)
        self.assertEqual(Team.objects.filter(sofascore_id__isnull=True).count(), 4)

    def test_duplicate_non_null_sofascore_event_id_raises_integrity_error(self):
        Match.objects.create(
            competition=self.competition,
            season=2024,
            home_team=self.team_a,
            away_team=self.team_b,
            utc_date=timezone.now(),
            sofascore_event_id=999,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Match.objects.create(
                    competition=self.competition,
                    season=2024,
                    home_team=self.team_c,
                    away_team=self.team_d,
                    utc_date=timezone.now() + timedelta(days=1),
                    sofascore_event_id=999,
                )


class ApiFootballSyncStateTest(TestCase):
    """ApiFootballSyncState checkpoint model (ADR-2)."""

    def setUp(self):
        self.competition = Competition.objects.create(
            api_id=2, name='La Liga', code='PD', country='Spain'
        )

    def test_can_create_and_query(self):
        state = ApiFootballSyncState.objects.create(
            competition=self.competition,
            season=2024,
            phase='fixtures',
        )
        fetched = ApiFootballSyncState.objects.get(pk=state.pk)
        self.assertEqual(fetched.competition, self.competition)
        self.assertEqual(fetched.season, 2024)
        self.assertEqual(fetched.phase, 'fixtures')
        self.assertEqual(fetched.status, ApiFootballSyncState.STATUS_NOT_STARTED)
        self.assertTrue(fetched.coverage_ok)
        self.assertEqual(fetched.processed_fixtures, 0)
        self.assertIsNone(fetched.last_fixture_id)
        self.assertIsNone(fetched.total_fixtures)

    def test_status_defaults_to_not_started(self):
        """
        Fix for verify-report WARNING-1: a boolean `done` cannot distinguish
        "never started" from "halted for budget". Lock in the tri-state
        `status` field's default value.
        """
        state = ApiFootballSyncState.objects.create(
            competition=self.competition, season=2024, phase='fixtures'
        )
        self.assertEqual(state.status, 'not_started')

    def test_status_transitions_are_persisted(self):
        """
        Prove the status field can move through the full tri-state (+1)
        lifecycle a real sync run needs: not_started -> in_progress ->
        halted_budget (or completed), and that `halted_budget` is
        distinguishable from both `not_started` and `completed` — the exact
        gap a boolean `done` could not cover.
        """
        state = ApiFootballSyncState.objects.create(
            competition=self.competition, season=2024, phase='detail'
        )
        self.assertEqual(state.status, ApiFootballSyncState.STATUS_NOT_STARTED)

        state.status = ApiFootballSyncState.STATUS_IN_PROGRESS
        state.save()
        state.refresh_from_db()
        self.assertEqual(state.status, ApiFootballSyncState.STATUS_IN_PROGRESS)

        state.status = ApiFootballSyncState.STATUS_HALTED_BUDGET
        state.save()
        state.refresh_from_db()
        self.assertEqual(state.status, ApiFootballSyncState.STATUS_HALTED_BUDGET)
        self.assertNotEqual(state.status, ApiFootballSyncState.STATUS_COMPLETED)
        self.assertNotEqual(state.status, ApiFootballSyncState.STATUS_NOT_STARTED)

        state.status = ApiFootballSyncState.STATUS_COMPLETED
        state.save()
        state.refresh_from_db()
        self.assertEqual(state.status, ApiFootballSyncState.STATUS_COMPLETED)

    def test_unique_together_competition_season_phase(self):
        ApiFootballSyncState.objects.create(
            competition=self.competition, season=2024, phase='fixtures'
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ApiFootballSyncState.objects.create(
                    competition=self.competition, season=2024, phase='fixtures'
                )

    def test_same_competition_season_different_phase_allowed(self):
        ApiFootballSyncState.objects.create(
            competition=self.competition, season=2024, phase='fixtures'
        )
        # Should not raise: different phase is a different row.
        ApiFootballSyncState.objects.create(
            competition=self.competition, season=2024, phase='detail'
        )
        self.assertEqual(
            ApiFootballSyncState.objects.filter(
                competition=self.competition, season=2024
            ).count(),
            2,
        )

    def test_db_table_name(self):
        self.assertEqual(ApiFootballSyncState._meta.db_table, 'apifootball_sync_state')


class ResetDatabaseBackupTest(TransactionTestCase):
    """
    reset_database.py must take a pre-wipe backup copy of db.sqlite3 (file
    copy, not dumpdata, per design ADR-6) and abort the wipe (no rows
    deleted) if that copy fails.

    `MatchOdds` has a `OneToOneField(Match, on_delete=CASCADE)`, so
    `Match.objects.all().delete()` cascades into the `match_odds` table
    (migration 0018_matchodds). `TransactionTestCase` (not `TestCase`) is
    required here because `reset_database` runs outside the outer atomic
    transaction `TestCase` wraps every test in.
    """

    def setUp(self):
        self.competition = Competition.objects.create(
            api_id=3, name='Bundesliga', code='BL1', country='Germany'
        )
        self.team_a = Team.objects.create(name='Team A', short_name='TMA', tla='TMA')
        self.team_b = Team.objects.create(name='Team B', short_name='TMB', tla='TMB')
        Match.objects.create(
            competition=self.competition,
            season=2024,
            home_team=self.team_a,
            away_team=self.team_b,
            utc_date=timezone.now(),
        )

    def test_backup_copy_invoked_before_wipe(self):
        """
        Success path (verify-report CRITICAL-1 fix): the ORIGINAL version of
        this test only asserted `shutil.copy2` was *called* with a `.bak-`
        suffixed path. Because Django substitutes an in-memory SQLite URI
        for the test DB, the REAL `shutil.copy2` raised OSError even in this
        "success" test — silently exercising the same abort branch as
        `test_wipe_aborts_when_backup_copy_fails` below, with zero proof the
        happy path (backup succeeds -> wipe actually proceeds) ever ran.
        Fix: mock `shutil.copy2` with a plain Mock() (no `wraps` of the real
        function, no `side_effect`) so it succeeds without touching the
        filesystem, then assert the wipe genuinely deleted rows. Paired with
        the failure-path test below, these two tests assert OPPOSITE
        outcomes (rows deleted vs. rows preserved) from the same setUp data,
        which is what proves the branch logic is real and not tautological.
        """
        from predictions.management.commands import reset_database as reset_database_module
        from django.core.management import call_command

        with mock.patch.object(
            reset_database_module.shutil, 'copy2'
        ) as mocked_copy2:
            mocked_copy2.return_value = None  # succeeds, touches no real file

            call_command('reset_database', '--confirm')

            self.assertTrue(mocked_copy2.called)
            args, _ = mocked_copy2.call_args
            self.assertIn('.bak-', str(args[1]))

        # The success branch must let the wipe proceed: rows from setUp are
        # actually deleted. If the control flow regressed to always-abort,
        # these counts would still be 1/2 and this assertion would fail.
        self.assertEqual(Match.objects.count(), 0)
        self.assertEqual(Team.objects.count(), 0)

    def test_wipe_aborts_when_backup_copy_fails(self):
        from predictions.management.commands import reset_database as reset_database_module
        from django.core.management import call_command

        with mock.patch.object(
            reset_database_module.shutil, 'copy2', side_effect=OSError('disk full')
        ):
            call_command('reset_database', '--confirm')

        # Nothing should have been deleted: backup failure aborts the wipe.
        self.assertEqual(Match.objects.count(), 1)
        self.assertEqual(Team.objects.count(), 2)


# ============================================================================
# PR2: predictions/api_football.py hardening (tasks 2.1-2.7)
# ============================================================================


class RateBudgetTest(TestCase):
    """RateBudget: header-driven remaining tracking + daily quota guard."""

    def test_default_limits_match_ultra_tier(self):
        budget = RateBudget()
        self.assertEqual(budget.minute_limit, 900)
        self.assertEqual(budget.daily_limit, 75000)
        self.assertEqual(budget.minute_remaining, 900)
        self.assertEqual(budget.daily_remaining, 75000)

    def test_update_from_headers_sets_daily_and_minute_remaining(self):
        budget = RateBudget()
        budget.update_from_headers({
            'x-ratelimit-requests-remaining': '500',
            'x-ratelimit-remaining': '120',
        })
        self.assertEqual(budget.daily_remaining, 500)
        self.assertEqual(budget.minute_remaining, 120)

    def test_update_from_headers_ignores_missing_headers(self):
        budget = RateBudget()
        budget.daily_remaining = 12345
        budget.minute_remaining = 678
        budget.update_from_headers({})
        self.assertEqual(budget.daily_remaining, 12345)
        self.assertEqual(budget.minute_remaining, 678)

    def test_check_daily_quota_raises_at_safety_margin(self):
        budget = RateBudget(safety_margin=50)
        budget.daily_remaining = 50
        with self.assertRaises(DailyQuotaExhausted):
            budget.check_daily_quota()

    def test_check_daily_quota_raises_below_safety_margin(self):
        budget = RateBudget(safety_margin=50)
        budget.daily_remaining = 10
        with self.assertRaises(DailyQuotaExhausted):
            budget.check_daily_quota()

    def test_check_daily_quota_does_not_raise_above_safety_margin(self):
        budget = RateBudget(safety_margin=50)
        budget.daily_remaining = 51
        budget.check_daily_quota()  # must not raise


class APIFootballRateBudgetIntegrationTest(TestCase):
    """RateBudget wired into APIFootball._make_request (not dead code)."""

    def setUp(self):
        self.api = APIFootball(api_key='test-key')

    def test_default_rate_limit_is_no_longer_legacy_10(self):
        self.assertEqual(self.api.rate_limit, 900)

    @mock.patch('predictions.api_football.requests.get')
    def test_make_request_raises_daily_quota_exhausted_before_request_when_budget_low(self, mock_get):
        self.api.budget.daily_remaining = 10
        with self.assertRaises(DailyQuotaExhausted):
            self.api._make_request('fixtures')
        mock_get.assert_not_called()

    @mock.patch('predictions.api_football.requests.get')
    def test_make_request_updates_budget_from_response_headers(self, mock_get):
        mock_response = mock.Mock()
        mock_response.status_code = 200
        mock_response.headers = {
            'x-ratelimit-requests-remaining': '400',
            'x-ratelimit-remaining': '80',
        }
        mock_response.json.return_value = {'response': []}
        mock_get.return_value = mock_response

        self.api._make_request('fixtures')

        self.assertEqual(self.api.budget.daily_remaining, 400)
        self.assertEqual(self.api.budget.minute_remaining, 80)

    @mock.patch('predictions.api_football.requests.get')
    def test_make_request_does_not_raise_when_budget_sufficient(self, mock_get):
        mock_response = mock.Mock()
        mock_response.status_code = 200
        mock_response.headers = {}
        mock_response.json.return_value = {'response': []}
        mock_get.return_value = mock_response

        self.api._make_request('fixtures')  # must not raise
        mock_get.assert_called_once()


class GetLeagueCoverageTest(TestCase):
    """get_league_coverage(league_id, season) -> statistics_fixtures bool (ADR-3b)."""

    def setUp(self):
        self.api = APIFootball(api_key='test-key')

    def test_returns_true_when_statistics_fixtures_covered(self):
        response = {'response': [{'seasons': [
            {'year': 2024, 'coverage': {'fixtures': {'statistics_fixtures': True}}}
        ]}]}
        with mock.patch.object(self.api, '_make_request', return_value=response):
            self.assertTrue(self.api.get_league_coverage(39, 2024))

    def test_returns_false_when_statistics_fixtures_explicitly_false(self):
        response = {'response': [{'seasons': [
            {'year': 2024, 'coverage': {'fixtures': {'statistics_fixtures': False}}}
        ]}]}
        with mock.patch.object(self.api, '_make_request', return_value=response):
            self.assertFalse(self.api.get_league_coverage(39, 2024))

    def test_returns_false_when_season_not_found(self):
        response = {'response': [{'seasons': [
            {'year': 2023, 'coverage': {'fixtures': {'statistics_fixtures': True}}}
        ]}]}
        with mock.patch.object(self.api, '_make_request', return_value=response):
            self.assertFalse(self.api.get_league_coverage(39, 2024))

    def test_returns_false_when_no_league_data(self):
        response = {'response': []}
        with mock.patch.object(self.api, '_make_request', return_value=response):
            self.assertFalse(self.api.get_league_coverage(39, 2024))


class GetFixtureEventsTest(TestCase):
    """APIFootball.get_fixture_events(fixture_id) (task 4.13, PR4b): new
    client method wrapping `/fixtures/events`, mirroring the pre-existing
    get_fixture_lineups pattern (same results-count-gated response
    unwrapping)."""

    def setUp(self):
        self.api = APIFootball(api_key='test-key')

    def test_returns_response_payload_when_results_present(self):
        response = {
            'results': 2,
            'response': [
                {'type': 'Goal', 'time': {'elapsed': 10}},
                {'type': 'Card', 'time': {'elapsed': 55}},
            ],
        }
        with mock.patch.object(self.api, '_make_request', return_value=response) as mock_request:
            result = self.api.get_fixture_events(555)
        mock_request.assert_called_once_with('fixtures/events', {'fixture': 555})
        self.assertEqual(result, response['response'])

    def test_returns_none_when_no_results(self):
        response = {'results': 0, 'response': []}
        with mock.patch.object(self.api, '_make_request', return_value=response):
            self.assertIsNone(self.api.get_fixture_events(555))

    def test_returns_none_when_results_key_absent(self):
        response = {'response': []}
        with mock.patch.object(self.api, '_make_request', return_value=response):
            self.assertIsNone(self.api.get_fixture_events(555))


class MapStatisticsToMatchFieldsTest(TestCase):
    """map_statistics_to_match_fields: ported mapper, drops saves_*/passes_*,
    keeps shots/corners/cards/fouls/offsides/possession, None (not 0) for
    absent stats (ADR-3c)."""

    def setUp(self):
        self.api = APIFootball(api_key='test-key')

    def test_maps_shots_corners_cards_fouls_offsides_possession_with_asymmetric_values(self):
        statistics = [
            {'team': {'name': 'Home FC'}, 'statistics': [
                {'type': 'Total Shots', 'value': 15},
                {'type': 'Shots on Goal', 'value': 7},
                {'type': 'Shots off Goal', 'value': 5},
                {'type': 'Blocked Shots', 'value': 3},
                {'type': 'Corner Kicks', 'value': 8},
                {'type': 'Yellow Cards', 'value': 2},
                {'type': 'Red Cards', 'value': 0},
                {'type': 'Fouls', 'value': 10},
                {'type': 'Offsides', 'value': 3},
                {'type': 'Ball Possession', 'value': '55%'},
            ]},
            {'team': {'name': 'Away FC'}, 'statistics': [
                {'type': 'Total Shots', 'value': 9},
                {'type': 'Shots on Goal', 'value': 4},
                {'type': 'Shots off Goal', 'value': 3},
                {'type': 'Blocked Shots', 'value': 2},
                {'type': 'Corner Kicks', 'value': 4},
                {'type': 'Yellow Cards', 'value': 3},
                {'type': 'Red Cards', 'value': 1},
                {'type': 'Fouls', 'value': 14},
                {'type': 'Offsides', 'value': 1},
                {'type': 'Ball Possession', 'value': '45%'},
            ]},
        ]

        result = self.api.map_statistics_to_match_fields(statistics)

        self.assertEqual(result['shots_home'], 15)
        self.assertEqual(result['shots_away'], 9)
        self.assertEqual(result['shots_on_target_home'], 7)
        self.assertEqual(result['shots_on_target_away'], 4)
        self.assertEqual(result['shots_off_target_home'], 5)
        self.assertEqual(result['shots_off_target_away'], 3)
        self.assertEqual(result['shots_blocked_home'], 3)
        self.assertEqual(result['shots_blocked_away'], 2)
        self.assertEqual(result['corners_home'], 8)
        self.assertEqual(result['corners_away'], 4)
        self.assertEqual(result['yellow_cards_home'], 2)
        self.assertEqual(result['yellow_cards_away'], 3)
        self.assertEqual(result['red_cards_home'], 0)
        self.assertEqual(result['red_cards_away'], 1)
        self.assertEqual(result['fouls_home'], 10)
        self.assertEqual(result['fouls_away'], 14)
        self.assertEqual(result['offsides_home'], 3)
        self.assertEqual(result['offsides_away'], 1)
        # Percentage stripped to int, not left as "55%" string.
        self.assertEqual(result['possession_home'], 55)
        self.assertEqual(result['possession_away'], 45)

    def test_drops_saves_and_passes_keys(self):
        statistics = [
            {'team': {'name': 'Home FC'}, 'statistics': [
                {'type': 'Total Shots', 'value': 10},
                {'type': 'Goalkeeper Saves', 'value': 5},
                {'type': 'Total passes', 'value': 400},
                {'type': 'Passes accurate', 'value': 350},
                {'type': 'Passes %', 'value': '87%'},
            ]},
            {'team': {'name': 'Away FC'}, 'statistics': [
                {'type': 'Total Shots', 'value': 8},
                {'type': 'Goalkeeper Saves', 'value': 3},
                {'type': 'Total passes', 'value': 300},
                {'type': 'Passes accurate', 'value': 240},
                {'type': 'Passes %', 'value': '80%'},
            ]},
        ]

        result = self.api.map_statistics_to_match_fields(statistics)

        for dropped_key in (
            'saves_home', 'saves_away',
            'passes_total_home', 'passes_total_away',
            'passes_accurate_home', 'passes_accurate_away',
        ):
            self.assertNotIn(dropped_key, result)

    def test_returns_none_for_stat_key_entirely_absent(self):
        statistics = [
            {'team': {'name': 'Home FC'}, 'statistics': [
                {'type': 'Total Shots', 'value': 10},
                # 'Red Cards' entirely absent from this team's stats list.
            ]},
            {'team': {'name': 'Away FC'}, 'statistics': [
                {'type': 'Total Shots', 'value': 8},
            ]},
        ]

        result = self.api.map_statistics_to_match_fields(statistics)

        self.assertIsNone(result['red_cards_home'])
        self.assertIsNone(result['red_cards_away'])

    def test_returns_none_for_stat_key_present_with_null_value(self):
        statistics = [
            {'team': {'name': 'Home FC'}, 'statistics': [
                {'type': 'Total Shots', 'value': 10},
                {'type': 'Fouls', 'value': None},
            ]},
            {'team': {'name': 'Away FC'}, 'statistics': [
                {'type': 'Total Shots', 'value': 8},
                {'type': 'Fouls', 'value': None},
            ]},
        ]

        result = self.api.map_statistics_to_match_fields(statistics)

        self.assertIsNone(result['fouls_home'])
        self.assertIsNone(result['fouls_away'])
        # Must not silently fall back to 0 -- None means "no data", not "zero".
        self.assertNotEqual(result['fouls_home'], 0)
        self.assertNotEqual(result['fouls_away'], 0)


class ExtractXgFromStatisticsRegressionTest(TestCase):
    """extract_xg_from_statistics (untouched, line ~276) must keep working
    unchanged alongside the new mapper, with no xg key collision between the
    two."""

    def setUp(self):
        self.api = APIFootball(api_key='test-key')
        self.statistics = [
            {'team': {'name': 'Home FC'}, 'statistics': [
                {'type': 'expected_goals', 'value': '1.8'},
            ]},
            {'team': {'name': 'Away FC'}, 'statistics': [
                {'type': 'expected_goals', 'value': '0.9'},
            ]},
        ]

    def test_extract_xg_from_statistics_still_populates_home_and_away(self):
        xg = self.api.extract_xg_from_statistics(self.statistics)
        self.assertEqual(xg['home_xg'], 1.8)
        self.assertEqual(xg['away_xg'], 0.9)

    def test_map_statistics_to_match_fields_output_has_no_xg_keys(self):
        mapped = self.api.map_statistics_to_match_fields(self.statistics)
        self.assertNotIn('home_xg', mapped)
        self.assertNotIn('away_xg', mapped)
        self.assertNotIn('xg_home', mapped)
        self.assertNotIn('xg_away', mapped)


# ============================================================================
# PR3a: sync_apifootball CLI skeleton + `leagues` action (tasks 3.1-3.6)
#
# Scope note: PR3 (Phase 3-4 in tasks obs #244) was split into PR3a/PR3b to
# stay under the ~400-line review budget (full PR3 forecast ~670-780 lines).
# This batch covers ONLY the CLI skeleton + `leagues` action (3.1-3.6). The
# `fixtures` action core logic (3.7-3.16) is PR3b, a separate future batch.
# ============================================================================


class SyncApifootballCommandArgsTest(TestCase):
    """CLI skeleton (design ADR-4, tasks 3.1/3.2): positional `action`
    argument with 9 choices, `--competitions`/`--seasons` parsing helpers,
    `--resume`/`--dry-run` default False. All actions, including `full`
    (PR4d) and `coachs` (roadmap gap #7), are implemented and require
    `--seasons`."""

    def test_action_is_required(self):
        with self.assertRaises(CommandError):
            call_command('sync_apifootball')

    def test_action_choices_are_enforced(self):
        with self.assertRaises(CommandError):
            call_command('sync_apifootball', 'bogus-action')

    def test_leagues_action_requires_seasons(self):
        with self.assertRaises(CommandError) as ctx:
            call_command('sync_apifootball', 'leagues')
        self.assertIn('--seasons', str(ctx.exception))

    def test_fixtures_action_requires_seasons(self):
        with self.assertRaises(CommandError) as ctx:
            call_command('sync_apifootball', 'fixtures')
        self.assertIn('--seasons', str(ctx.exception))

    def test_competitions_default_to_all_league_map_codes(self):
        from predictions.management.commands.sync_apifootball import Command

        cmd = Command()
        cmd.api = APIFootball(api_key='test-key')
        self.assertEqual(cmd._parse_competitions(None), list(cmd.api.LEAGUE_MAP.keys()))

    def test_competitions_parsed_from_comma_separated_string(self):
        from predictions.management.commands.sync_apifootball import Command

        cmd = Command()
        cmd.api = APIFootball(api_key='test-key')
        self.assertEqual(cmd._parse_competitions('PL,PD'), ['PL', 'PD'])

    def test_seasons_parsed_to_int_list(self):
        from predictions.management.commands.sync_apifootball import Command

        cmd = Command()
        self.assertEqual(cmd._parse_seasons('2023,2024'), [2023, 2024])

    def test_resume_and_dry_run_default_false(self):
        from predictions.management.commands.sync_apifootball import Command

        parser = Command().create_parser('manage.py', 'sync_apifootball')
        options = parser.parse_args(['leagues', '--seasons', '2024'])
        self.assertFalse(options.resume)
        self.assertFalse(options.dry_run)

    def test_detail_action_requires_seasons(self):
        # `detail` is implemented (PR4a, tasks 4.1/4.2); replaces the
        # obsolete "raises not implemented" stub test -- same requirement
        # pattern as leagues/fixtures.
        with self.assertRaises(CommandError) as ctx:
            call_command('sync_apifootball', 'detail')
        self.assertIn('--seasons', str(ctx.exception))

    def test_full_action_requires_seasons(self):
        # `full` is implemented (PR4d); replaces the obsolete "raises not
        # implemented" stub test -- same requirement pattern as the other
        # actions.
        with self.assertRaises(CommandError) as ctx:
            call_command('sync_apifootball', 'full')
        self.assertIn('--seasons', str(ctx.exception))

    def test_coachs_action_requires_seasons(self):
        # `coachs` (roadmap gap #7) is implemented; same generic requirement
        # enforced in handle() for every action, confirmed here so this
        # gap's change didn't regress it.
        with self.assertRaises(CommandError) as ctx:
            call_command('sync_apifootball', 'coachs')
        self.assertIn('--seasons', str(ctx.exception))

    def test_injuries_action_requires_seasons(self):
        # `injuries` (sdd/match-injuries-panel PR1) is implemented; same
        # generic requirement enforced in handle() for every action.
        with self.assertRaises(CommandError) as ctx:
            call_command('sync_apifootball', 'injuries')
        self.assertIn('--seasons', str(ctx.exception))


class SyncLeaguesActionTest(TestCase):
    """`leagues` action (tasks 3.3/3.4): upserts Competition rows from
    LEAGUE_MAP (id) + get_league_info (name/country/type/logo, fetched live
    from /leagues?id=X); re-running does not duplicate rows."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39, 'PD': 140}
        self.mock_api.get_league_coverage.return_value = True
        self.mock_api.get_league_info.side_effect = lambda league_id: {
            39: {'name': 'Premier League', 'type': 'League', 'logo': 'https://logo/pl.png',
                 'country_name': 'England', 'country_code': 'GB', 'country_flag': 'https://flag/gb.svg'},
            140: {'name': 'La Liga', 'type': 'League', 'logo': 'https://logo/pd.png',
                  'country_name': 'Spain', 'country_code': 'ES', 'country_flag': 'https://flag/es.svg'},
        }[league_id]

    def test_upserts_competition_row_from_api_league_info(self):
        call_command('sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024')

        competition = Competition.objects.get(api_football_id=39)
        self.assertEqual(competition.code, 'PL')
        self.assertEqual(competition.name, 'Premier League')
        self.assertEqual(competition.country, 'England')
        self.assertEqual(competition.country_code, 'GB')
        self.assertEqual(competition.league_type, 'League')

    def test_calls_get_league_info_once_per_requested_competition(self):
        call_command(
            'sync_apifootball', 'leagues', '--competitions', 'PL,PD', '--seasons', '2024'
        )

        self.mock_api.get_league_info.assert_any_call(39)
        self.mock_api.get_league_info.assert_any_call(140)
        self.assertEqual(self.mock_api.get_league_info.call_count, 2)

    def test_rerun_does_not_duplicate_competition_rows(self):
        call_command('sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024')
        call_command('sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024')

        self.assertEqual(Competition.objects.filter(api_football_id=39).count(), 1)

    def test_calls_get_league_coverage_for_each_requested_competition(self):
        call_command(
            'sync_apifootball', 'leagues', '--competitions', 'PL,PD', '--seasons', '2024'
        )

        self.mock_api.get_league_coverage.assert_any_call(39, 2024)
        self.mock_api.get_league_coverage.assert_any_call(140, 2024)

    def test_uses_all_league_map_codes_when_competitions_not_specified(self):
        call_command('sync_apifootball', 'leagues', '--seasons', '2024')

        self.assertEqual(Competition.objects.filter(api_football_id__in=[39, 140]).count(), 2)


class SyncLeaguesCoverageCheckpointTest(TestCase):
    """`leagues` action seeds/updates ApiFootballSyncState(phase='fixtures')
    per (competition, season) from the coverage probe (tasks 3.5/3.6)."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_league_info.return_value = {}

    def test_seeds_sync_state_row_with_true_coverage(self):
        self.mock_api.get_league_coverage.return_value = True

        call_command('sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024')

        competition = Competition.objects.get(api_football_id=39)
        state = ApiFootballSyncState.objects.get(
            competition=competition, season=2024, phase='fixtures'
        )
        self.assertTrue(state.coverage_ok)

    def test_seeds_sync_state_row_with_false_coverage(self):
        self.mock_api.get_league_coverage.return_value = False

        call_command('sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024')

        competition = Competition.objects.get(api_football_id=39)
        state = ApiFootballSyncState.objects.get(
            competition=competition, season=2024, phase='fixtures'
        )
        self.assertFalse(state.coverage_ok)

    def test_rerun_updates_existing_row_instead_of_duplicating(self):
        self.mock_api.get_league_coverage.return_value = True
        call_command('sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024')

        self.mock_api.get_league_coverage.return_value = False
        call_command('sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024')

        self.assertEqual(
            ApiFootballSyncState.objects.filter(phase='fixtures', season=2024).count(), 1
        )
        state = ApiFootballSyncState.objects.get(season=2024, phase='fixtures')
        self.assertFalse(state.coverage_ok)

    def test_seeds_one_row_per_season_when_multiple_seasons_requested(self):
        self.mock_api.get_league_coverage.return_value = True

        call_command(
            'sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2023,2024'
        )

        self.assertEqual(ApiFootballSyncState.objects.filter(phase='fixtures').count(), 2)


class SyncApifootballRefreshTrendsTest(TestCase):
    """Approval test for the handle() -> _refresh_trends() extraction
    (sdd/live-match-sync PR1)."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_league_info.return_value = {}
        self.mock_api.get_league_coverage.return_value = True

        self.trends_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.refresh_team_trends'
        )
        self.mock_refresh_trends = self.trends_patcher.start()
        self.addCleanup(self.trends_patcher.stop)

        competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        Match.objects.create(
            api_id=555, competition=competition, season=2024,
            home_team=home, away_team=away, status='SCHEDULED',
            utc_date=timezone.now(),
        )
        self.expected_team_ids = sorted([home.id, away.id])

    def test_refreshes_team_trends_for_teams_in_scope_after_action(self):
        call_command('sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024')

        self.mock_refresh_trends.assert_called_once()
        called_team_ids = sorted(self.mock_refresh_trends.call_args[0][0])
        self.assertEqual(called_team_ids, self.expected_team_ids)

    def test_dry_run_skips_trend_refresh(self):
        call_command(
            'sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024', '--dry-run',
        )

        self.mock_refresh_trends.assert_not_called()


# ============================================================================
# sync_scheduled (sdd/live-match-sync PR2): settings.SYNC_SEASON + scope
# resolution (Phase 2) and the command's core orchestration logic (Phase 3).
# See sdd/live-match-sync/spec and /design (ADR-1..ADR-4) for the full
# rationale -- summarized in each test's docstring below.
# ============================================================================


class SyncScheduledSettingsTest(TestCase):
    """Phase 2 task 2.1: settings.SYNC_SEASON exists (read from the
    SYNC_SEASON env var, same os.getenv convention as SECRET_KEY/DEBUG/
    ALLOWED_HOSTS in settings.py)."""

    def test_settings_module_defines_sync_season(self):
        from django.conf import settings

        self.assertTrue(hasattr(settings, 'SYNC_SEASON'))


class SyncScheduledAllowlistTest(TestCase):
    """Spec: 'Fixed Action Allowlist and Order' -- exactly fixtures/detail/
    standings/odds/injuries, in that order, and nothing else (task 3.1,
    extended by sdd/match-injuries-panel task 2.7: 'injuries' qualifies
    because its queryset is bounded by INJURIES_LOOKAHEAD_DAYS +
    INJURIES_REFRESH_TTL_HOURS, design D4)."""

    def test_scheduled_actions_allowlist_is_exact_and_ordered(self):
        from predictions.management.commands.sync_scheduled import SCHEDULED_ACTIONS

        self.assertEqual(
            SCHEDULED_ACTIONS, ('fixtures', 'detail', 'standings', 'odds', 'injuries')
        )


class SyncScheduledScopeResolutionTest(TestCase):
    """Phase 2 tasks 2.2-2.4: season/competition resolution (design ADR-1)."""

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        ApiFootballSyncState.objects.create(
            competition=self.competition, season=2024, phase='fixtures',
        )

        self.sync_cmd_patcher = mock.patch(
            'predictions.management.commands.sync_scheduled.SyncApifootballCommand'
        )
        mock_sync_cmd_class = self.sync_cmd_patcher.start()
        self.addCleanup(self.sync_cmd_patcher.stop)
        self.mock_cmd = mock_sync_cmd_class.return_value

        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_scheduled.APIFootball'
        )
        self.mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)

    def test_resolve_competitions_ignores_coverage_ok_and_status(self):
        """design ADR-1: 'Do NOT filter coverage_ok=True' / 'Do NOT filter
        status' -- a halted_budget, coverage_ok=False row must still be
        picked up, while a different season or a non-'fixtures' phase must
        not."""
        from predictions.management.commands.sync_scheduled import Command

        competition_pd = Competition.objects.create(
            code='PD', api_football_id=140, name='La Liga', country='Spain'
        )
        ApiFootballSyncState.objects.create(
            competition=competition_pd, season=2024, phase='fixtures',
            coverage_ok=False, status=ApiFootballSyncState.STATUS_HALTED_BUDGET,
        )
        # Decoys: different season, and a non-'fixtures' phase for the same
        # season -- neither should be picked up.
        ApiFootballSyncState.objects.create(competition=competition_pd, season=2025, phase='fixtures')
        ApiFootballSyncState.objects.create(competition=self.competition, season=2024, phase='detail')

        cmd = Command()
        result = cmd._resolve_competitions(2024)

        self.assertEqual(sorted(result), ['PD', 'PL'])

    def test_season_cli_override_takes_precedence_over_settings(self):
        with override_settings(SYNC_SEASON='2099'):
            call_command('sync_scheduled', '--season', '2024')

        self.mock_cmd.run_fixtures.assert_called_once_with(
            competitions=['PL'], seasons=[2024], resume=False, dry_run=False, matchday=None,
        )

    @override_settings(SYNC_SEASON=None)
    def test_missing_sync_season_logs_error_and_exits_cleanly_without_constructing_api(self):
        call_command('sync_scheduled')

        self.mock_api_class.assert_not_called()

    @override_settings(SYNC_SEASON='not-an-int')
    def test_non_integer_sync_season_logs_error_and_exits_cleanly_without_constructing_api(self):
        call_command('sync_scheduled')

        self.mock_api_class.assert_not_called()

    @override_settings(SYNC_SEASON='2030')
    def test_zero_resolved_competitions_logs_error_and_exits_cleanly_without_constructing_api(self):
        # 2030 has no ApiFootballSyncState rows in this test's fixtures.
        call_command('sync_scheduled')

        self.mock_api_class.assert_not_called()


class SyncScheduledCoreLogicTest(TestCase):
    """Phase 3 tasks 3.2-3.6: fixed order, single shared Command instance
    with `.api` set before any run_* call, per-action exception isolation,
    single `_refresh_trends` call (design ADR-2/ADR-3)."""

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        ApiFootballSyncState.objects.create(
            competition=self.competition, season=2024, phase='fixtures',
        )

        self.sync_cmd_patcher = mock.patch(
            'predictions.management.commands.sync_scheduled.SyncApifootballCommand'
        )
        mock_sync_cmd_class = self.sync_cmd_patcher.start()
        self.addCleanup(self.sync_cmd_patcher.stop)
        self.mock_sync_cmd_class = mock_sync_cmd_class
        self.mock_cmd = mock_sync_cmd_class.return_value

        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_scheduled.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value

    @override_settings(SYNC_SEASON='2024')
    def test_instantiates_sync_apifootball_command_exactly_once(self):
        call_command('sync_scheduled')

        self.mock_sync_cmd_class.assert_called_once()

    @override_settings(SYNC_SEASON='2024')
    def test_api_is_set_on_the_shared_instance_before_any_run_call(self):
        """design ADR-2 gotcha: self.api is normally only assigned inside
        sync_apifootball.Command.handle(), never __init__ -- sync_scheduled
        must set it manually before calling any run_*."""
        seen_api_at_call_time = []
        self.mock_cmd.run_fixtures.side_effect = (
            lambda **kw: seen_api_at_call_time.append(self.mock_cmd.api)
        )

        call_command('sync_scheduled')

        self.assertEqual(seen_api_at_call_time, [self.mock_api])

    @override_settings(SYNC_SEASON='2024')
    def test_runs_the_four_actions_in_fixed_order(self):
        call_order = []
        self.mock_cmd.run_fixtures.side_effect = lambda **kw: call_order.append('fixtures')
        self.mock_cmd.run_detail.side_effect = lambda **kw: call_order.append('detail')
        self.mock_cmd.run_standings.side_effect = lambda **kw: call_order.append('standings')
        self.mock_cmd.run_odds.side_effect = lambda **kw: call_order.append('odds')

        call_command('sync_scheduled')

        self.assertEqual(call_order, ['fixtures', 'detail', 'standings', 'odds'])
        self.mock_cmd.run_fixtures.assert_called_once_with(
            competitions=['PL'], seasons=[2024], resume=False, dry_run=False, matchday=None,
        )
        self.mock_cmd.run_odds.assert_called_once_with(
            competitions=['PL'], seasons=[2024], resume=False, dry_run=False, matchday=None,
        )

    @override_settings(SYNC_SEASON='2024')
    def test_exception_in_one_action_does_not_stop_the_others(self):
        """spec: 'Per-Action Exception Isolation' -- an unexpected exception
        from run_detail must not prevent run_standings/run_odds from being
        attempted, and the command must still exit 0 (call_command must not
        raise)."""
        self.mock_cmd.run_detail.side_effect = RuntimeError('boom')

        call_command('sync_scheduled')

        self.mock_cmd.run_fixtures.assert_called_once()
        self.mock_cmd.run_detail.assert_called_once()
        self.mock_cmd.run_standings.assert_called_once()
        self.mock_cmd.run_odds.assert_called_once()

    @override_settings(SYNC_SEASON='2024')
    def test_refreshes_trends_once_after_all_four_actions(self):
        call_command('sync_scheduled')

        self.mock_cmd._refresh_trends.assert_called_once_with(['PL'], [2024])

    @override_settings(SYNC_SEASON='2024')
    def test_dry_run_forwarded_to_every_action_and_skips_trend_refresh(self):
        call_command('sync_scheduled', '--dry-run')

        self.mock_cmd.run_fixtures.assert_called_once_with(
            competitions=['PL'], seasons=[2024], resume=False, dry_run=True, matchday=None,
        )
        self.mock_cmd._refresh_trends.assert_not_called()


class SyncScheduledPreMatchLineupsWiringTest(TestCase):
    """sync_scheduled calls sync_pre_match_lineups (via call_command) right
    after normalize_match_odds, forwarding the same competitions/season/
    dry_run already resolved in handle() -- same log-and-continue pattern
    as normalize_match_odds on an unexpected exception."""

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        ApiFootballSyncState.objects.create(
            competition=self.competition, season=2024, phase='fixtures',
        )

        self.sync_cmd_patcher = mock.patch(
            'predictions.management.commands.sync_scheduled.SyncApifootballCommand'
        )
        self.sync_cmd_patcher.start()
        self.addCleanup(self.sync_cmd_patcher.stop)

        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_scheduled.APIFootball'
        )
        self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)

        self.call_command_patcher = mock.patch(
            'predictions.management.commands.sync_scheduled.call_command'
        )
        self.mock_call_command = self.call_command_patcher.start()
        self.addCleanup(self.call_command_patcher.stop)

    @override_settings(SYNC_SEASON='2024')
    def test_calls_sync_pre_match_lineups_with_resolved_args(self):
        call_command('sync_scheduled')

        self.mock_call_command.assert_any_call(
            'sync_pre_match_lineups', competitions='PL', season=2024, dry_run=False,
        )

    @override_settings(SYNC_SEASON='2024')
    def test_dry_run_is_forwarded_to_sync_pre_match_lineups(self):
        call_command('sync_scheduled', '--dry-run')

        self.mock_call_command.assert_any_call(
            'sync_pre_match_lineups', competitions='PL', season=2024, dry_run=True,
        )

    @override_settings(SYNC_SEASON='2024')
    def test_exception_from_sync_pre_match_lineups_does_not_crash_the_tick(self):
        def side_effect(name, *args, **kwargs):
            if name == 'sync_pre_match_lineups':
                raise RuntimeError('boom')

        self.mock_call_command.side_effect = side_effect

        call_command('sync_scheduled')  # must not raise


class SyncPreMatchLineupsCommandTest(TestCase):
    """sync_pre_match_lineups: fetches API-Football confirmed lineups for
    SCHEDULED matches inside the pre-kickoff window (LOOKBACK_MINUTES/
    LOOKAHEAD_MINUTES), leaving unconfirmed/out-of-window/already-fetched
    matches untouched."""

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        self.team_a = Team.objects.create(name='Team A', api_id=1001)
        self.team_b = Team.objects.create(name='Team B', api_id=2002)

        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_pre_match_lineups.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value

    def _make_match(self, api_id, minutes_from_now, status='SCHEDULED', lineups_data=None):
        return Match.objects.create(
            competition=self.competition, season=2024, api_id=api_id,
            home_team=self.team_a, away_team=self.team_b,
            utc_date=timezone.now() + timedelta(minutes=minutes_from_now),
            status=status, lineups_data=lineups_data,
        )

    def test_match_inside_window_without_lineups_gets_fetched_and_saved(self):
        match = self._make_match(api_id=1, minutes_from_now=50)
        raw_lineups = [{'team': {'id': 1001}, 'startXI': [], 'substitutes': []}]
        self.mock_api.get_fixture_lineups.return_value = raw_lineups

        call_command('sync_pre_match_lineups')

        match.refresh_from_db()
        self.assertEqual(match.lineups_data, raw_lineups)
        self.mock_api.get_fixture_lineups.assert_called_once_with(1)

    def test_match_outside_window_is_left_alone(self):
        match = self._make_match(api_id=2, minutes_from_now=200)

        call_command('sync_pre_match_lineups')

        match.refresh_from_db()
        self.assertIsNone(match.lineups_data)
        self.mock_api.get_fixture_lineups.assert_not_called()

    def test_match_already_having_lineups_data_is_skipped(self):
        self._make_match(api_id=3, minutes_from_now=50, lineups_data=[{'already': 'set'}])

        call_command('sync_pre_match_lineups')

        self.mock_api.get_fixture_lineups.assert_not_called()

    def test_empty_api_response_leaves_lineups_data_none_for_retry(self):
        match = self._make_match(api_id=4, minutes_from_now=50)
        self.mock_api.get_fixture_lineups.return_value = None

        call_command('sync_pre_match_lineups')

        match.refresh_from_db()
        self.assertIsNone(match.lineups_data)

    def test_daily_quota_exhausted_stops_loop_without_crashing_or_losing_progress(self):
        match_1 = self._make_match(api_id=5, minutes_from_now=40)
        match_2 = self._make_match(api_id=6, minutes_from_now=50)
        raw_lineups = [{'team': {'id': 1001}, 'startXI': [], 'substitutes': []}]

        def side_effect(fixture_id):
            if fixture_id == match_1.api_id:
                return raw_lineups
            raise DailyQuotaExhausted()

        self.mock_api.get_fixture_lineups.side_effect = side_effect

        call_command('sync_pre_match_lineups')  # must not raise

        match_1.refresh_from_db()
        match_2.refresh_from_db()
        self.assertEqual(match_1.lineups_data, raw_lineups)
        self.assertIsNone(match_2.lineups_data)


# ============================================================================
# sdd/player-stat-sync-coverage: NORMALIZE_PLAYERS_LOOKBACK_DAYS setting
# (Phase 1), --since-days on normalize_match_players (Phase 2), and the
# events/lineups/players normalizer chain wired into sync_scheduled
# (Phase 3). See sdd/player-stat-sync-coverage/spec and /design for the
# full rationale.
# ============================================================================


class NormalizePlayersLookbackSettingTest(TestCase):
    """Phase 1 task 1.1: settings.NORMALIZE_PLAYERS_LOOKBACK_DAYS exists and
    defaults to 7 (mirrors SyncScheduledSettingsTest's pattern)."""

    def test_settings_module_defines_normalize_players_lookback_days_default_7(self):
        from django.conf import settings

        self.assertTrue(hasattr(settings, 'NORMALIZE_PLAYERS_LOOKBACK_DAYS'))
        self.assertEqual(settings.NORMALIZE_PLAYERS_LOOKBACK_DAYS, 7)


def _players_data_row(player_api_id, shots):
    return [{
        'team': {'id': 1},
        'players': [{
            'player': {'id': player_api_id},
            'statistics': [{
                'games': {'rating': '7.0', 'minutes': 90},
                'shots': {'total': shots, 'on': shots},
            }],
        }],
    }]


class NormalizeMatchPlayersSinceDaysTest(TestCase):
    """Phase 2 tasks 2.1-2.4: --since-days filters on Match.utc_date, applied
    AFTER --competitions and BEFORE --limit (spec: 'Lookback-window scoping
    for player-stat normalization')."""

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        self.home = Team.objects.create(api_id=33, name='Manchester City', short_name='Man City', tla='MCI')
        self.away = Team.objects.create(api_id=34, name='Liverpool', short_name='Liverpool', tla='LIV')
        self.player = Player.objects.create(
            name='Erling Haaland', short_name='Haaland', api_id=1001, position='FW'
        )

        self.recent_match = Match.objects.create(
            api_id=901, competition=self.competition, season=2025,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=timezone.now() - timedelta(days=1),
            players_data=_players_data_row(1001, shots=5),
        )
        self.old_match = Match.objects.create(
            api_id=902, competition=self.competition, season=2025,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=timezone.now() - timedelta(days=30),
            players_data=_players_data_row(1001, shots=7),
        )
        self.recent_mps = MatchPlayerStats.objects.create(
            match=self.recent_match, player=self.player, team=self.home,
        )
        self.old_mps = MatchPlayerStats.objects.create(
            match=self.old_match, player=self.player, team=self.home,
        )

    def test_since_days_only_updates_matches_inside_window(self):
        call_command('normalize_match_players', '--since-days', '7')

        self.recent_mps.refresh_from_db()
        self.old_mps.refresh_from_db()
        self.assertEqual(self.recent_mps.shots, 5)
        self.assertEqual(self.old_mps.shots, 0)

    def test_without_since_days_processes_regardless_of_age(self):
        call_command('normalize_match_players')

        self.recent_mps.refresh_from_db()
        self.old_mps.refresh_from_db()
        self.assertEqual(self.recent_mps.shots, 5)
        self.assertEqual(self.old_mps.shots, 7)

    def test_since_days_zero_behaves_as_unbounded(self):
        call_command('normalize_match_players', '--since-days', '0')

        self.recent_mps.refresh_from_db()
        self.old_mps.refresh_from_db()
        self.assertEqual(self.recent_mps.shots, 5)
        self.assertEqual(self.old_mps.shots, 7)

    def test_since_days_with_limit_together_does_not_raise(self):
        """Ordering constraint: --since-days must filter BEFORE --limit
        slices the queryset, or Django raises 'Cannot filter a query once a
        slice has been taken'."""
        call_command('normalize_match_players', '--since-days', '7', '--limit', '1')

        self.recent_mps.refresh_from_db()
        self.old_mps.refresh_from_db()
        self.assertEqual(self.recent_mps.shots, 5)
        self.assertEqual(self.old_mps.shots, 0)


class SyncScheduledNormalizerChainTest(TestCase):
    """Phase 3 tasks 3.1-3.4: normalize_match_events/lineups/players wired
    into sync_scheduled's post-action normalization step, in that exact
    order after normalize_match_odds, each error-isolated (spec: 'Chain
    execution order and failure isolation'). Extended by
    sdd/match-injuries-panel task 2.9: normalize_match_injuries runs right
    after normalize_match_odds and before normalize_match_events (design
    D4 -- no dependency on MatchIncident, keeps the mandatory-ordering
    events->lineups->players block contiguous)."""

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        ApiFootballSyncState.objects.create(
            competition=self.competition, season=2024, phase='fixtures',
        )

        self.sync_cmd_patcher = mock.patch(
            'predictions.management.commands.sync_scheduled.SyncApifootballCommand'
        )
        mock_sync_cmd_class = self.sync_cmd_patcher.start()
        self.addCleanup(self.sync_cmd_patcher.stop)
        self.mock_cmd = mock_sync_cmd_class.return_value

        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_scheduled.APIFootball'
        )
        self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)

        self.call_command_patcher = mock.patch(
            'predictions.management.commands.sync_scheduled.call_command'
        )
        self.mock_call_command = self.call_command_patcher.start()
        self.addCleanup(self.call_command_patcher.stop)

    @override_settings(SYNC_SEASON='2024')
    def test_normalizer_chain_runs_in_fixed_order_after_odds(self):
        call_command('sync_scheduled')

        names = [c.args[0] for c in self.mock_call_command.call_args_list]
        self.assertEqual(names, [
            'normalize_match_odds', 'normalize_match_injuries', 'normalize_match_events',
            'normalize_match_lineups', 'normalize_match_players', 'sync_pre_match_lineups',
            'snapshot_forecasts', 'score_forecasts',
        ])

    @override_settings(SYNC_SEASON='2024', NORMALIZE_PLAYERS_LOOKBACK_DAYS=3)
    def test_normalizer_chain_kwargs_scoped_by_competitions_and_dry_run(self):
        call_command('sync_scheduled')

        for call in self.mock_call_command.call_args_list:
            self.assertEqual(call.kwargs['competitions'], 'PL')
            self.assertEqual(call.kwargs['dry_run'], False)

        players_call = next(
            c for c in self.mock_call_command.call_args_list
            if c.args[0] == 'normalize_match_players'
        )
        self.assertEqual(players_call.kwargs['since_days'], 3)

    @override_settings(SYNC_SEASON='2024')
    def test_normalizer_exception_isolated_others_still_run(self):
        """spec: a failure in normalize_match_events must not block
        normalize_match_lineups/normalize_match_players or _refresh_trends
        in the same tick."""
        def _side_effect(name, **kwargs):
            if name == 'normalize_match_events':
                raise RuntimeError('boom')
        self.mock_call_command.side_effect = _side_effect

        call_command('sync_scheduled')  # must not raise

        names = [c.args[0] for c in self.mock_call_command.call_args_list]
        self.assertEqual(names, [
            'normalize_match_odds', 'normalize_match_injuries', 'normalize_match_events',
            'normalize_match_lineups', 'normalize_match_players', 'sync_pre_match_lineups',
            'snapshot_forecasts', 'score_forecasts',
        ])
        self.mock_cmd._refresh_trends.assert_called_once()

    @override_settings(SYNC_SEASON='2024')
    def test_dry_run_forwarded_to_all_normalizers_and_skips_forecast_tick(self):
        """snapshot/score run inside the `if not dry_run` block, so a
        --dry-run tick must NOT invoke them (nor _refresh_trends) -- but
        every invoked call still carries `dry_run=True`."""
        call_command('sync_scheduled', '--dry-run')

        self.assertEqual(len(self.mock_call_command.call_args_list), 6)
        for call in self.mock_call_command.call_args_list:
            self.assertEqual(call.kwargs['dry_run'], True)
        self.mock_cmd._refresh_trends.assert_not_called()
        self.assertFalse(any(
            c.args[0] in ('snapshot_forecasts', 'score_forecasts')
            for c in self.mock_call_command.call_args_list
        ))


# ============================================================================
# PR3a review fix-pass (post-hoc, same batch): items found by an independent
# fresh-context review of the PR3a diff. See
# sdd/apifootball-base-restructure/apply-progress-pr3a (engram) for the
# original PR3a scope; this section covers only the review findings.
# ============================================================================


class SyncLeaguesApiFootballIdCollisionTest(TestCase):
    """Review finding #1 (CRITICAL): pre-existing Competition rows seeded by
    the OLD football-data.org importer (import_leagues.py) use a DIFFERENT
    `api_id` numbering than API-Football (e.g. PL=17 vs PL=39). `leagues`
    must match on `code` (the identifier shared by both providers) and
    populate the new `api_football_id` field in place, never creating a
    duplicate Competition row, and must be idempotent on re-run."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_league_coverage.return_value = True
        self.mock_api.get_league_info.return_value = {}

        # Legacy row: seeded by the old football-data.org scheme (api_id=17
        # for PL), no api_football_id set yet -- mirrors real pre-existing
        # DB state (Competition rows survive the wipe, design ADR-6).
        self.legacy_competition = Competition.objects.create(
            api_id=17, code='PL', name='Premier League', country='England'
        )

    def test_existing_row_gets_api_football_id_populated_in_place(self):
        call_command('sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024')

        self.assertEqual(Competition.objects.filter(code='PL').count(), 1)
        self.legacy_competition.refresh_from_db()
        self.assertEqual(self.legacy_competition.api_football_id, 39)
        # Legacy api_id (old numbering) must be left untouched.
        self.assertEqual(self.legacy_competition.api_id, 17)

    def test_rerun_is_idempotent_no_duplicate(self):
        call_command('sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024')
        call_command('sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024')

        self.assertEqual(Competition.objects.filter(code='PL').count(), 1)
        self.assertEqual(Competition.objects.filter(api_football_id=39).count(), 1)


class SyncLeaguesDryRunTest(TestCase):
    """Review finding #2: `--dry-run` is parsed but was never honored by
    `run_leagues`. Must leave Competition/ApiFootballSyncState row counts
    unchanged, even though coverage is still probed for reporting."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_league_coverage.return_value = True
        self.mock_api.get_league_info.return_value = {}

    def test_dry_run_does_not_write_competition_or_sync_state_rows(self):
        call_command(
            'sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024',
            '--dry-run',
        )

        self.assertEqual(Competition.objects.count(), 0)
        self.assertEqual(ApiFootballSyncState.objects.count(), 0)
        # Coverage is still checked so the dry-run report is accurate.
        self.mock_api.get_league_coverage.assert_called_once_with(39, 2024)

    def test_dry_run_leaves_pre_existing_rows_untouched(self):
        Competition.objects.create(api_id=17, code='PL', name='Premier League', country='England')

        call_command(
            'sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024',
            '--dry-run',
        )

        self.assertEqual(Competition.objects.count(), 1)
        self.assertEqual(ApiFootballSyncState.objects.count(), 0)
        competition = Competition.objects.get(code='PL')
        self.assertIsNone(competition.api_football_id)


# ============================================================================
# PR3b: `fixtures` action core upsert loop (tasks 3.7-3.12). Replaces the
# PR3a stub (previously covered by SyncFixturesStubTest, now obsolete since
# `fixtures` is implemented and no longer raises CommandError).
# ============================================================================


class SyncFixturesTeamMatchUpsertTest(TestCase):
    """`fixtures` action (tasks 3.7/3.8): given a mocked
    get_fixtures_by_league_season payload, upserts Team rows (by api_id) for
    home+away and a Match row (by api_id) with competition/season/teams/
    utc_date/status/scores/HT-scores. Covers status mapping and the
    unknown-status fallback."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_league_info.return_value = {}

    def _fixture_entry(self, fixture_id=555, status_short='FT', home_id=33, away_id=34):
        return {
            'fixture': {
                'id': fixture_id,
                'date': '2024-08-17T14:00:00+00:00',
                'status': {'short': status_short},
            },
            'teams': {
                'home': {'id': home_id, 'name': 'Manchester United'},
                'away': {'id': away_id, 'name': 'Newcastle'},
            },
            'goals': {'home': 2, 'away': 1},
            'score': {'halftime': {'home': 1, 'away': 0}},
        }

    def test_creates_team_rows_for_home_and_away(self):
        self.mock_api.get_fixtures_by_league_season.return_value = [self._fixture_entry()]

        call_command('sync_apifootball', 'fixtures', '--competitions', 'PL', '--seasons', '2024')

        self.assertTrue(Team.objects.filter(api_id=33).exists())
        self.assertTrue(Team.objects.filter(api_id=34).exists())

    def test_updates_existing_team_without_duplicating(self):
        Team.objects.create(api_id=33, name='Man Utd', short_name='Man Utd', tla='MUN')
        self.mock_api.get_fixtures_by_league_season.return_value = [self._fixture_entry()]

        call_command('sync_apifootball', 'fixtures', '--competitions', 'PL', '--seasons', '2024')

        self.assertEqual(Team.objects.filter(api_id=33).count(), 1)
        self.assertEqual(Team.objects.get(api_id=33).name, 'Manchester United')

    def test_creates_match_row_with_expected_fields(self):
        self.mock_api.get_fixtures_by_league_season.return_value = [self._fixture_entry()]

        call_command('sync_apifootball', 'fixtures', '--competitions', 'PL', '--seasons', '2024')

        match = Match.objects.get(api_id=555)
        self.assertEqual(match.season, 2024)
        self.assertEqual(match.competition.code, 'PL')
        self.assertEqual(match.home_team.api_id, 33)
        self.assertEqual(match.away_team.api_id, 34)
        self.assertEqual(match.home_score, 2)
        self.assertEqual(match.away_score, 1)
        self.assertEqual(match.home_score_ht, 1)
        self.assertEqual(match.away_score_ht, 0)

    def test_status_ft_maps_to_finished(self):
        self.mock_api.get_fixtures_by_league_season.return_value = [
            self._fixture_entry(status_short='FT')
        ]
        call_command('sync_apifootball', 'fixtures', '--competitions', 'PL', '--seasons', '2024')
        self.assertEqual(Match.objects.get(api_id=555).status, 'FINISHED')

    def test_status_ns_maps_to_scheduled(self):
        self.mock_api.get_fixtures_by_league_season.return_value = [
            self._fixture_entry(status_short='NS')
        ]
        call_command('sync_apifootball', 'fixtures', '--competitions', 'PL', '--seasons', '2024')
        self.assertEqual(Match.objects.get(api_id=555).status, 'SCHEDULED')

    def test_status_pst_maps_to_postponed(self):
        self.mock_api.get_fixtures_by_league_season.return_value = [
            self._fixture_entry(status_short='PST')
        ]
        call_command('sync_apifootball', 'fixtures', '--competitions', 'PL', '--seasons', '2024')
        self.assertEqual(Match.objects.get(api_id=555).status, 'POSTPONED')

    def test_unknown_status_falls_back_to_scheduled(self):
        self.mock_api.get_fixtures_by_league_season.return_value = [
            self._fixture_entry(status_short='WEIRD')
        ]
        call_command('sync_apifootball', 'fixtures', '--competitions', 'PL', '--seasons', '2024')
        self.assertEqual(Match.objects.get(api_id=555).status, 'SCHEDULED')


class SyncFixturesCheckpointWriteTest(TestCase):
    """`fixtures` action (tasks 3.9/3.10): after processing a comp+season,
    ApiFootballSyncState(phase='fixtures') is updated with total_fixtures/
    processed_fixtures/status=COMPLETED; the row is created even if
    `leagues` never ran for that pair (fixtures must not hard-depend on
    leagues having run)."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_league_info.return_value = {}

    def _fixture_entry(self, fixture_id):
        return {
            'fixture': {'id': fixture_id, 'date': '2024-08-17T14:00:00+00:00', 'status': {'short': 'FT'}},
            'teams': {'home': {'id': 33, 'name': 'A'}, 'away': {'id': 34, 'name': 'B'}},
            'goals': {'home': 1, 'away': 0},
            'score': {'halftime': {'home': 0, 'away': 0}},
        }

    def test_creates_checkpoint_row_without_leagues_having_run(self):
        self.assertFalse(
            ApiFootballSyncState.objects.filter(season=2024, phase='fixtures').exists()
        )
        self.mock_api.get_fixtures_by_league_season.return_value = [
            self._fixture_entry(1), self._fixture_entry(2)
        ]

        call_command('sync_apifootball', 'fixtures', '--competitions', 'PL', '--seasons', '2024')

        state = ApiFootballSyncState.objects.get(season=2024, phase='fixtures')
        self.assertEqual(state.total_fixtures, 2)
        self.assertEqual(state.processed_fixtures, 2)
        self.assertEqual(state.status, ApiFootballSyncState.STATUS_COMPLETED)

    def test_updates_existing_checkpoint_row_instead_of_duplicating(self):
        competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        ApiFootballSyncState.objects.create(
            competition=competition, season=2024, phase='fixtures',
            status=ApiFootballSyncState.STATUS_NOT_STARTED,
        )
        self.mock_api.get_fixtures_by_league_season.return_value = [self._fixture_entry(1)]

        call_command('sync_apifootball', 'fixtures', '--competitions', 'PL', '--seasons', '2024')

        self.assertEqual(
            ApiFootballSyncState.objects.filter(season=2024, phase='fixtures').count(), 1
        )
        state = ApiFootballSyncState.objects.get(season=2024, phase='fixtures')
        self.assertEqual(state.status, ApiFootballSyncState.STATUS_COMPLETED)

    def test_checkpoint_counts_match_payload_length(self):
        self.mock_api.get_fixtures_by_league_season.return_value = [
            self._fixture_entry(i) for i in range(5)
        ]

        call_command('sync_apifootball', 'fixtures', '--competitions', 'PL', '--seasons', '2024')

        state = ApiFootballSyncState.objects.get(season=2024, phase='fixtures')
        self.assertEqual(state.total_fixtures, 5)
        self.assertEqual(state.processed_fixtures, 5)


class SyncFixturesIdempotencyTest(TestCase):
    """`fixtures` action (tasks 3.11/3.12): spec scenario "Re-run fixtures is
    a no-op" -- given Match.api_id=555 already exists, re-running fixtures
    with the same mocked payload updates the row in place; Match/Team counts
    are unchanged after the 2nd run."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_league_info.return_value = {}
        self.mock_api.get_fixtures_by_league_season.return_value = [{
            'fixture': {'id': 555, 'date': '2024-08-17T14:00:00+00:00', 'status': {'short': 'FT'}},
            'teams': {
                'home': {'id': 33, 'name': 'Manchester United'},
                'away': {'id': 34, 'name': 'Newcastle'},
            },
            'goals': {'home': 2, 'away': 1},
            'score': {'halftime': {'home': 1, 'away': 0}},
        }]

    def test_rerun_does_not_duplicate_match_or_team_rows(self):
        call_command('sync_apifootball', 'fixtures', '--competitions', 'PL', '--seasons', '2024')
        call_command('sync_apifootball', 'fixtures', '--competitions', 'PL', '--seasons', '2024')

        self.assertEqual(Match.objects.count(), 1)
        self.assertEqual(Team.objects.count(), 2)

    def test_rerun_updates_existing_match_row_in_place(self):
        call_command('sync_apifootball', 'fixtures', '--competitions', 'PL', '--seasons', '2024')
        match_id_before = Match.objects.get(api_id=555).id

        self.mock_api.get_fixtures_by_league_season.return_value[0]['goals'] = {
            'home': 3, 'away': 1,
        }
        call_command('sync_apifootball', 'fixtures', '--competitions', 'PL', '--seasons', '2024')

        match = Match.objects.get(api_id=555)
        self.assertEqual(match.id, match_id_before)
        self.assertEqual(match.home_score, 3)


class SyncFixturesResumeFlagTest(TestCase):
    """`fixtures` action `--resume` (tasks 3.13/3.14): comp+season pairs
    whose checkpoint ApiFootballSyncState(phase='fixtures').status ==
    COMPLETED are skipped entirely (no get_fixtures_by_league_season call
    issued for that pair) so a resumed multi-day sync doesn't re-fetch
    already-finished seasons; without --resume, all requested pairs are
    (re-)processed regardless of checkpoint status (catches
    postponed/rescheduled fixtures)."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_fixtures_by_league_season.return_value = []

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        # 2023 already fully synced; 2024 still pending.
        ApiFootballSyncState.objects.create(
            competition=self.competition, season=2023, phase='fixtures',
            status=ApiFootballSyncState.STATUS_COMPLETED,
        )

    def test_resume_skips_pair_with_completed_checkpoint(self):
        call_command(
            'sync_apifootball', 'fixtures', '--competitions', 'PL',
            '--seasons', '2023,2024', '--resume',
        )

        self.mock_api.get_fixtures_by_league_season.assert_any_call('PL', 2024)
        called_seasons = [
            call.args[1] for call in self.mock_api.get_fixtures_by_league_season.call_args_list
        ]
        self.assertNotIn(2023, called_seasons)

    def test_without_resume_processes_completed_pair_again(self):
        call_command(
            'sync_apifootball', 'fixtures', '--competitions', 'PL',
            '--seasons', '2023,2024',
        )

        self.mock_api.get_fixtures_by_league_season.assert_any_call('PL', 2023)
        self.mock_api.get_fixtures_by_league_season.assert_any_call('PL', 2024)

    def test_resume_still_processes_non_completed_checkpoint(self):
        ApiFootballSyncState.objects.filter(season=2023).update(
            status=ApiFootballSyncState.STATUS_HALTED_BUDGET
        )

        call_command(
            'sync_apifootball', 'fixtures', '--competitions', 'PL',
            '--seasons', '2023,2024', '--resume',
        )

        self.mock_api.get_fixtures_by_league_season.assert_any_call('PL', 2023)
        self.mock_api.get_fixtures_by_league_season.assert_any_call('PL', 2024)


class SyncFixturesDryRunTest(TestCase):
    """`fixtures` action `--dry-run` (tasks 3.15/3.16): mirrors the pattern
    already used by `run_leagues` (SyncLeaguesDryRunTest) -- no Team/Match/
    ApiFootballSyncState rows are created or modified, but the command still
    logs planned counts (fixtures are still fetched for an accurate
    dry-run report)."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_league_info.return_value = {}
        self.mock_api.get_fixtures_by_league_season.return_value = [{
            'fixture': {'id': 555, 'date': '2024-08-17T14:00:00+00:00', 'status': {'short': 'FT'}},
            'teams': {
                'home': {'id': 33, 'name': 'Manchester United'},
                'away': {'id': 34, 'name': 'Newcastle'},
            },
            'goals': {'home': 2, 'away': 1},
            'score': {'halftime': {'home': 1, 'away': 0}},
        }]

    def test_dry_run_does_not_write_team_match_or_sync_state_rows(self):
        call_command(
            'sync_apifootball', 'fixtures', '--competitions', 'PL',
            '--seasons', '2024', '--dry-run',
        )

        self.assertEqual(Team.objects.count(), 0)
        self.assertEqual(Match.objects.count(), 0)
        self.assertEqual(ApiFootballSyncState.objects.count(), 0)
        # Fixtures are still fetched so the dry-run report reflects real counts.
        self.mock_api.get_fixtures_by_league_season.assert_called_once_with('PL', 2024)

    def test_dry_run_leaves_pre_existing_match_row_untouched(self):
        competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        home = Team.objects.create(api_id=33, name='Old Name', short_name='Old', tla='OLD')
        away = Team.objects.create(api_id=34, name='Newcastle', short_name='Newcastle', tla='NEW')
        Match.objects.create(
            api_id=555, competition=competition, season=2024,
            home_team=home, away_team=away, status='SCHEDULED',
            utc_date=timezone.now(),
        )

        call_command(
            'sync_apifootball', 'fixtures', '--competitions', 'PL',
            '--seasons', '2024', '--dry-run',
        )

        self.assertEqual(Match.objects.count(), 1)
        match = Match.objects.get(api_id=555)
        self.assertEqual(match.status, 'SCHEDULED')
        self.assertEqual(Team.objects.get(api_id=33).name, 'Old Name')


class SyncFixturesInfoQuotaExhaustionTest(TestCase):
    """`DailyQuotaExhausted` from the new `get_league_info` call in
    `run_fixtures` (only reached when no Competition row exists yet) must be
    caught and stop the run cleanly, without creating a half-written
    Competition row or fetching fixtures."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_league_info.side_effect = DailyQuotaExhausted('quota exhausted')

    def test_quota_exhaustion_halts_without_crashing_or_creating_competition(self):
        call_command('sync_apifootball', 'fixtures', '--competitions', 'PL', '--seasons', '2024')

        self.assertFalse(Competition.objects.filter(code='PL').exists())
        self.mock_api.get_fixtures_by_league_season.assert_not_called()


class ParseSeasonsInvalidInputTest(TestCase):
    """Review finding #5: `--seasons abc` must raise a clear CommandError,
    not a raw ValueError."""

    def test_non_integer_season_raises_command_error_with_clear_message(self):
        from predictions.management.commands.sync_apifootball import Command

        cmd = Command()
        with self.assertRaises(CommandError) as ctx:
            cmd._parse_seasons('abc')
        self.assertIn('Invalid --seasons value', str(ctx.exception))

    def test_call_command_with_non_integer_seasons_raises_command_error(self):
        with self.assertRaises(CommandError) as ctx:
            call_command('sync_apifootball', 'leagues', '--seasons', 'abc')
        self.assertIn('Invalid --seasons value', str(ctx.exception))


class SyncLeaguesBudgetExhaustionTest(TestCase):
    """Review finding #6: `DailyQuotaExhausted` from `get_league_coverage`
    must be caught, the (competition, season) checkpoint marked
    `STATUS_HALTED_BUDGET`, and the run stopped cleanly -- not crash."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_league_info.return_value = {}
        self.mock_api.get_league_coverage.side_effect = DailyQuotaExhausted('quota exhausted')

    def test_quota_exhaustion_marks_checkpoint_halted_instead_of_crashing(self):
        call_command('sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024')

        competition = Competition.objects.get(code='PL')
        state = ApiFootballSyncState.objects.get(
            competition=competition, season=2024, phase='fixtures'
        )
        self.assertEqual(state.status, ApiFootballSyncState.STATUS_HALTED_BUDGET)


class SyncLeaguesInfoQuotaExhaustionTest(TestCase):
    """`DailyQuotaExhausted` from `get_league_info` (the new call added ahead
    of the Competition upsert, replacing LEAGUE_METADATA) must be caught and
    stop the run cleanly, same "budget exhaustion is global" pattern as
    `get_league_coverage` (SyncLeaguesBudgetExhaustionTest) -- not crash, and
    not leave a half-written Competition row."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_league_info.side_effect = DailyQuotaExhausted('quota exhausted')

    def test_quota_exhaustion_halts_without_crashing_or_creating_competition(self):
        call_command('sync_apifootball', 'leagues', '--competitions', 'PL', '--seasons', '2024')

        self.assertFalse(Competition.objects.filter(code='PL').exists())
        self.mock_api.get_league_coverage.assert_not_called()


# ============================================================================
# PR4a/PR4b/PR4c: `detail` action core (tasks 4.1-4.10, Phase 5-6). Scope:
# statistics fetch + mapper application + stats_synced_at sentinel +
# coverage-aware skip + idempotency + checkpoint write (phase='detail')
# (PR4a), events/lineups fetch+storage (PR4b), and real `--resume`/
# `--dry-run` support plus mid-loop DailyQuotaExhausted handling (PR4c, see
# SyncDetailResumeDryRunTest/SyncDetailBudgetExhaustionTest below). `full`
# composition is covered separately (PR4d, see SyncFullActionCompositionTest
# below). Replaces the obsolete SyncApifootballCommandArgsTest.test_detail_
# action_raises_not_implemented (see that class's edit above).
# ============================================================================


class SyncDetailCoverageSkipTest(TestCase):
    """`detail` action (tasks 4.3/4.4): coverage-aware detail fetching --
    reads `coverage_ok` from the EXISTING ApiFootballSyncState(phase=
    'fixtures') row (already set by `leagues`; avoids re-probing /leagues,
    design ADR-2 rationale). When coverage_ok is False, the whole
    (competition, season) pair is skipped -- no statistics request issued
    for any of its fixtures. When no fixtures-phase checkpoint row exists
    yet, defaults to covered=True (permissive fallback, matches
    ApiFootballSyncState.coverage_ok's own model default)."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        self.match = Match.objects.create(
            api_id=555, competition=self.competition, season=2024,
            home_team=home, away_team=away, status='FINISHED',
            utc_date=timezone.now(),
        )

    def test_no_coverage_skips_all_requests_for_pair(self):
        ApiFootballSyncState.objects.create(
            competition=self.competition, season=2024, phase='fixtures',
            coverage_ok=False,
        )

        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')

        self.mock_api.get_fixture_statistics.assert_not_called()
        self.match.refresh_from_db()
        self.assertIsNone(self.match.stats_synced_at)

    def test_no_fixtures_checkpoint_row_defaults_to_covered(self):
        self.mock_api.get_fixture_statistics.return_value = [
            {'team': {'name': 'Home'}, 'statistics': []},
            {'team': {'name': 'Away'}, 'statistics': []},
        ]
        self.mock_api.map_statistics_to_match_fields.return_value = {}
        self.mock_api.extract_xg_from_statistics.return_value = {
            'home_xg': None, 'away_xg': None,
        }
        self.mock_api.get_fixture_events.return_value = None
        self.mock_api.get_fixture_lineups.return_value = None
        self.mock_api.get_fixture_players.return_value = None
        self.mock_api.get_fixture_injuries.return_value = None

        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')

        self.mock_api.get_fixture_statistics.assert_called_once_with(555)


class SyncDetailCoreTest(TestCase):
    """`detail` action (tasks 4.5/4.6): for a FINISHED Match lacking
    stats_synced_at, fetches statistics via get_fixture_statistics, applies
    map_statistics_to_match_fields + extract_xg_from_statistics (both
    PR2-hardened client methods), and sets stats_synced_at to now. A
    SCHEDULED (not yet finished) Match is never processed."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        self.match = Match.objects.create(
            api_id=555, competition=self.competition, season=2024,
            home_team=home, away_team=away, status='FINISHED',
            utc_date=timezone.now(),
        )
        self.mock_api.get_fixture_statistics.return_value = [
            {'team': {'name': 'Home'}, 'statistics': [
                {'type': 'Total Shots', 'value': 10},
                {'type': 'Corner Kicks', 'value': 5},
            ]},
            {'team': {'name': 'Away'}, 'statistics': [
                {'type': 'Total Shots', 'value': 6},
                {'type': 'Corner Kicks', 'value': 3},
            ]},
        ]
        self.mock_api.map_statistics_to_match_fields.return_value = {
            'shots_home': 10, 'shots_away': 6,
            'corners_home': 5, 'corners_away': 3,
        }
        self.mock_api.extract_xg_from_statistics.return_value = {
            'home_xg': 1.8, 'away_xg': 0.9,
        }
        self.mock_api.get_fixture_events.return_value = None
        self.mock_api.get_fixture_lineups.return_value = None
        self.mock_api.get_fixture_players.return_value = None
        self.mock_api.get_fixture_injuries.return_value = None

    def test_fetches_statistics_for_pending_finished_match(self):
        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')
        self.mock_api.get_fixture_statistics.assert_called_once_with(555)

    def test_applies_mapped_statistics_to_match(self):
        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')
        self.match.refresh_from_db()
        self.assertEqual(self.match.shots_home, 10)
        self.assertEqual(self.match.shots_away, 6)
        self.assertEqual(self.match.corners_home, 5)
        self.assertEqual(self.match.corners_away, 3)

    def test_applies_xg_from_statistics(self):
        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')
        self.match.refresh_from_db()
        self.assertEqual(self.match.xg_home, 1.8)
        self.assertEqual(self.match.xg_away, 0.9)

    def test_sets_stats_synced_at(self):
        before = timezone.now()
        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')
        self.match.refresh_from_db()
        self.assertIsNotNone(self.match.stats_synced_at)
        self.assertGreaterEqual(self.match.stats_synced_at, before)

    def test_scheduled_match_is_not_processed(self):
        self.match.status = 'SCHEDULED'
        self.match.save()

        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')

        self.mock_api.get_fixture_statistics.assert_not_called()


class SyncDetailIdempotencyTest(TestCase):
    """`detail` action (tasks 4.7/4.8): spec scenario "Re-run detail skips
    synced matches" -- a Match with stats_synced_at already set is excluded
    from the pending queryset unconditionally (no flag needed); no
    statistics request/budget is spent on it, and its timestamp is left
    untouched."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_fixture_statistics.return_value = None
        self.mock_api.map_statistics_to_match_fields.return_value = None
        self.mock_api.extract_xg_from_statistics.return_value = {
            'home_xg': None, 'away_xg': None,
        }
        self.mock_api.get_fixture_events.return_value = None
        self.mock_api.get_fixture_lineups.return_value = None
        self.mock_api.get_fixture_players.return_value = None
        self.mock_api.get_fixture_injuries.return_value = None

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        self.synced_match = Match.objects.create(
            api_id=555, competition=self.competition, season=2024,
            home_team=home, away_team=away, status='FINISHED',
            utc_date=timezone.now(), stats_synced_at=timezone.now(),
        )

    def test_already_synced_match_is_skipped(self):
        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')
        self.mock_api.get_fixture_statistics.assert_not_called()

    def test_already_synced_match_timestamp_unchanged(self):
        original = self.synced_match.stats_synced_at
        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')
        self.synced_match.refresh_from_db()
        self.assertEqual(self.synced_match.stats_synced_at, original)


class SyncDetailEventsLineupsTest(TestCase):
    """`detail` action (tasks 4.15/4.16, PR4b): for a pending FINISHED
    Match, also fetches events (get_fixture_events) and lineups
    (get_fixture_lineups) and persists the raw payloads onto
    Match.events_data/Match.lineups_data, in the SAME per-match pass as the
    statistics fetch, before stats_synced_at is set (closes the gap between
    stats_synced_at's docstring -- "estadisticas detalladas stats/eventos/
    lineups" -- and PR4a's statistics-only scope). A missing events/lineups
    payload (None from the client) is stored as None, never blocks the
    sentinel from being set."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_fixture_statistics.return_value = None
        self.mock_api.map_statistics_to_match_fields.return_value = None
        self.mock_api.extract_xg_from_statistics.return_value = {
            'home_xg': None, 'away_xg': None,
        }
        self.mock_api.get_fixture_events.return_value = [
            {'type': 'Goal', 'time': {'elapsed': 23}},
        ]
        self.mock_api.get_fixture_lineups.return_value = [
            {'team': {'name': 'Home'}, 'formation': '4-3-3'},
        ]
        self.mock_api.get_fixture_players.return_value = None
        self.mock_api.get_fixture_injuries.return_value = None

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        self.match = Match.objects.create(
            api_id=555, competition=self.competition, season=2024,
            home_team=home, away_team=away, status='FINISHED',
            utc_date=timezone.now(),
        )

    def test_fetches_events_for_pending_finished_match(self):
        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')
        self.mock_api.get_fixture_events.assert_called_once_with(555)

    def test_fetches_lineups_for_pending_finished_match(self):
        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')
        self.mock_api.get_fixture_lineups.assert_called_once_with(555)

    def test_persists_events_data_onto_match(self):
        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')
        self.match.refresh_from_db()
        self.assertEqual(self.match.events_data, [{'type': 'Goal', 'time': {'elapsed': 23}}])

    def test_persists_lineups_data_onto_match(self):
        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')
        self.match.refresh_from_db()
        self.assertEqual(self.match.lineups_data, [{'team': {'name': 'Home'}, 'formation': '4-3-3'}])

    def test_missing_events_and_lineups_still_sets_sentinel(self):
        self.mock_api.get_fixture_events.return_value = None
        self.mock_api.get_fixture_lineups.return_value = None

        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')

        self.match.refresh_from_db()
        self.assertIsNone(self.match.events_data)
        self.assertIsNone(self.match.lineups_data)
        self.assertIsNotNone(self.match.stats_synced_at)


class SyncDetailCheckpointTest(TestCase):
    """`detail` action (tasks 4.9/4.10): after processing a (competition,
    season) pair, ApiFootballSyncState(phase='detail') is created/updated
    with total_fixtures/processed_fixtures/last_fixture_id (highest
    processed api_id)/status=COMPLETED. Created even with zero pending
    matches (all already synced)."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_fixture_statistics.return_value = None
        self.mock_api.map_statistics_to_match_fields.return_value = None
        self.mock_api.extract_xg_from_statistics.return_value = {
            'home_xg': None, 'away_xg': None,
        }
        self.mock_api.get_fixture_events.return_value = None
        self.mock_api.get_fixture_lineups.return_value = None
        self.mock_api.get_fixture_players.return_value = None
        self.mock_api.get_fixture_injuries.return_value = None

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        Match.objects.create(
            api_id=555, competition=self.competition, season=2024,
            home_team=home, away_team=away, status='FINISHED', utc_date=timezone.now(),
        )
        Match.objects.create(
            api_id=556, competition=self.competition, season=2024,
            home_team=home, away_team=away, status='FINISHED', utc_date=timezone.now(),
        )

    def test_creates_checkpoint_row_with_expected_counts(self):
        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')

        state = ApiFootballSyncState.objects.get(
            competition=self.competition, season=2024, phase='detail'
        )
        self.assertEqual(state.total_fixtures, 2)
        self.assertEqual(state.processed_fixtures, 2)
        self.assertEqual(state.last_fixture_id, 556)
        self.assertEqual(state.status, ApiFootballSyncState.STATUS_COMPLETED)

    def test_updates_existing_checkpoint_row_instead_of_duplicating(self):
        ApiFootballSyncState.objects.create(
            competition=self.competition, season=2024, phase='detail',
            status=ApiFootballSyncState.STATUS_NOT_STARTED,
        )

        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')

        self.assertEqual(
            ApiFootballSyncState.objects.filter(season=2024, phase='detail').count(), 1
        )

    def test_no_pending_matches_still_creates_completed_checkpoint(self):
        Match.objects.all().update(stats_synced_at=timezone.now())

        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')

        state = ApiFootballSyncState.objects.get(
            competition=self.competition, season=2024, phase='detail'
        )
        self.assertEqual(state.total_fixtures, 0)
        self.assertEqual(state.processed_fixtures, 0)


class SyncDetailResumeDryRunTest(TestCase):
    """`detail` action (PR4c): real `--resume`/`--dry-run` support.

    `--dry-run` must not issue any statistics request and must not write
    an ApiFootballSyncState(phase='detail') checkpoint. `--resume` must
    skip the whole (competition, season) pair when a phase='detail'
    checkpoint already exists with status=STATUS_COMPLETED, and must run
    normally when no checkpoint exists (or it exists with a different
    status)."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_fixture_statistics.return_value = None
        self.mock_api.map_statistics_to_match_fields.return_value = None
        self.mock_api.extract_xg_from_statistics.return_value = {
            'home_xg': None, 'away_xg': None,
        }
        self.mock_api.get_fixture_events.return_value = None
        self.mock_api.get_fixture_lineups.return_value = None
        self.mock_api.get_fixture_players.return_value = None
        self.mock_api.get_fixture_injuries.return_value = None

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        self.match = Match.objects.create(
            api_id=555, competition=self.competition, season=2024,
            home_team=home, away_team=away, status='FINISHED',
            utc_date=timezone.now(),
        )

    def test_dry_run_does_not_call_statistics_endpoint(self):
        call_command(
            'sync_apifootball', 'detail', '--competitions', 'PL',
            '--seasons', '2024', '--dry-run',
        )
        self.mock_api.get_fixture_statistics.assert_not_called()

    def test_dry_run_does_not_set_stats_synced_at(self):
        call_command(
            'sync_apifootball', 'detail', '--competitions', 'PL',
            '--seasons', '2024', '--dry-run',
        )
        self.match.refresh_from_db()
        self.assertIsNone(self.match.stats_synced_at)

    def test_dry_run_does_not_write_detail_checkpoint(self):
        call_command(
            'sync_apifootball', 'detail', '--competitions', 'PL',
            '--seasons', '2024', '--dry-run',
        )
        self.assertFalse(
            ApiFootballSyncState.objects.filter(
                competition=self.competition, season=2024, phase='detail',
            ).exists()
        )

    def test_resume_skips_pair_with_completed_detail_checkpoint(self):
        ApiFootballSyncState.objects.create(
            competition=self.competition, season=2024, phase='detail',
            status=ApiFootballSyncState.STATUS_COMPLETED,
        )

        call_command(
            'sync_apifootball', 'detail', '--competitions', 'PL',
            '--seasons', '2024', '--resume',
        )

        self.mock_api.get_fixture_statistics.assert_not_called()

    def test_resume_runs_normally_without_existing_checkpoint(self):
        call_command(
            'sync_apifootball', 'detail', '--competitions', 'PL',
            '--seasons', '2024', '--resume',
        )

        self.mock_api.get_fixture_statistics.assert_called_once_with(555)

    def test_resume_runs_normally_with_non_completed_checkpoint(self):
        ApiFootballSyncState.objects.create(
            competition=self.competition, season=2024, phase='detail',
            status=ApiFootballSyncState.STATUS_HALTED_BUDGET,
        )

        call_command(
            'sync_apifootball', 'detail', '--competitions', 'PL',
            '--seasons', '2024', '--resume',
        )

        self.mock_api.get_fixture_statistics.assert_called_once_with(555)


class SyncDetailBudgetExhaustionTest(TestCase):
    """`detail` action (PR4c): DailyQuotaExhausted raised mid-loop by any of
    the 5 per-match API calls must be caught -- matches already saved
    before the failing call keep their stats_synced_at, an
    ApiFootballSyncState(phase='detail') checkpoint is written with
    status=STATUS_HALTED_BUDGET and processed_fixtures/last_fixture_id
    reflecting only what was actually persisted, and the command returns
    without propagating the exception."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.map_statistics_to_match_fields.return_value = None
        self.mock_api.extract_xg_from_statistics.return_value = {
            'home_xg': None, 'away_xg': None,
        }
        self.mock_api.get_fixture_events.return_value = None
        self.mock_api.get_fixture_lineups.return_value = None
        self.mock_api.get_fixture_players.return_value = None
        self.mock_api.get_fixture_injuries.return_value = None
        self.mock_api.get_fixture_statistics.side_effect = [
            None, DailyQuotaExhausted('quota exhausted'),
        ]

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        self.match1 = Match.objects.create(
            api_id=555, competition=self.competition, season=2024,
            home_team=home, away_team=away, status='FINISHED',
            utc_date=timezone.now(),
        )
        self.match2 = Match.objects.create(
            api_id=556, competition=self.competition, season=2024,
            home_team=home, away_team=away, status='FINISHED',
            utc_date=timezone.now(),
        )

    def test_does_not_propagate_exception(self):
        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')

    def test_first_match_synced_second_not(self):
        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')

        self.match1.refresh_from_db()
        self.match2.refresh_from_db()
        self.assertIsNotNone(self.match1.stats_synced_at)
        self.assertIsNone(self.match2.stats_synced_at)

    def test_writes_halted_budget_checkpoint(self):
        call_command('sync_apifootball', 'detail', '--competitions', 'PL', '--seasons', '2024')

        state = ApiFootballSyncState.objects.get(
            competition=self.competition, season=2024, phase='detail',
        )
        self.assertEqual(state.status, ApiFootballSyncState.STATUS_HALTED_BUDGET)
        self.assertEqual(state.processed_fixtures, 1)
        self.assertEqual(state.last_fixture_id, 555)


# ============================================================================
# PR4d: `full` action (roadmap gap #2, architecture/roadmap-api-football-
# endpoints) -- sequential composition of the six other actions. Only the
# composition itself is under test here (call order + forwarded kwargs);
# each phase's own behaviour is already covered by its dedicated test class
# above, so `run_*` is mocked out rather than re-exercised.
# ============================================================================


class SyncFullActionCompositionTest(TestCase):
    """`full` action (PR4d): calls leagues/fixtures/detail/standings/
    players/team_stats/odds, in that order, forwarding competitions/
    seasons/resume/dry_run/matchday unchanged to each."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        mock_api_class.return_value.LEAGUE_MAP = {'PL': 39}

    def test_calls_all_phases_in_order_with_forwarded_kwargs(self):
        from predictions.management.commands.sync_apifootball import Command

        call_order = []
        phase_names = (
            'run_leagues', 'run_fixtures', 'run_detail',
            'run_standings', 'run_players', 'run_team_stats', 'run_odds',
        )
        patchers = [
            mock.patch.object(Command, name, side_effect=lambda name=name, **kw: call_order.append((name, kw)))
            for name in phase_names
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

        call_command(
            'sync_apifootball', 'full', '--competitions', 'PL', '--seasons', '2024',
            '--resume', '--dry-run', '--matchday', '5',
        )

        self.assertEqual([name for name, _ in call_order], list(phase_names))
        for _, kwargs in call_order:
            self.assertEqual(kwargs['competitions'], ['PL'])
            self.assertEqual(kwargs['seasons'], [2024])
            self.assertTrue(kwargs['resume'])
            self.assertTrue(kwargs['dry_run'])
            self.assertEqual(kwargs['matchday'], 5)

    def test_full_action_requires_seasons(self):
        with self.assertRaises(CommandError) as ctx:
            call_command('sync_apifootball', 'full', '--competitions', 'PL')
        self.assertIn('--seasons', str(ctx.exception))


# ============================================================================
# `coachs` action (roadmap gap #7, architecture/roadmap-api-football-
# endpoints): per-team sync of /coachs, upserting Coach rows with
# tenure_start_date derived from the active (end=None) career entry -- the
# concrete field a future "new manager bounce" feature would read. Same
# per-team, no-checkpoint shape as `run_team_stats`/`run_standings`.
# ============================================================================


class SyncCoachsActionTest(TestCase):
    """`coachs` action: for each team with at least one Match in the given
    competition+season, calls get_coach_by_team(team.api_id) and upserts one
    Coach row per entry returned. Uses the REAL APIFootball.parse_coach_entry
    (not mocked) so this also covers the parsing integration end-to-end;
    parse_coach_entry itself is additionally unit-tested in isolation below
    (ApiFootballParseCoachEntryTest)."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.parse_coach_entry = APIFootball.parse_coach_entry

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        self.home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        self.away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        Match.objects.create(
            api_id=555, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=timezone.now(),
        )

        self.coach_entry = {
            'id': 1001,
            'name': 'Test Coach',
            'nationality': 'Argentina',
            'birth': {'date': '1975-05-01'},
            'photo': 'https://example.com/coach.png',
            'team': {'id': 33, 'name': 'Home'},
            'career': [
                {'team': {'id': 33, 'name': 'Home'}, 'start': '2016-07-01', 'end': None},
                {'team': {'id': 99, 'name': 'Old Team'}, 'start': '2008-06-01', 'end': '2012-06-30'},
            ],
        }

        def get_coach_by_team_side_effect(team_id):
            if team_id == 33:
                return [self.coach_entry]
            return []

        self.mock_api.get_coach_by_team.side_effect = get_coach_by_team_side_effect

    def test_calls_get_coach_by_team_for_each_team_with_matches(self):
        call_command('sync_apifootball', 'coachs', '--competitions', 'PL', '--seasons', '2024')
        called_team_ids = {call.args[0] for call in self.mock_api.get_coach_by_team.call_args_list}
        self.assertEqual(called_team_ids, {33, 34})

    def test_upserts_coach_with_tenure_start_date_from_active_career_entry(self):
        call_command('sync_apifootball', 'coachs', '--competitions', 'PL', '--seasons', '2024')
        coach = Coach.objects.get(api_id=1001)
        self.assertEqual(str(coach.tenure_start_date), '2016-07-01')

    def test_coach_team_matched_by_team_api_id(self):
        call_command('sync_apifootball', 'coachs', '--competitions', 'PL', '--seasons', '2024')
        coach = Coach.objects.get(api_id=1001)
        self.assertEqual(coach.team_id, self.home.id)

    def test_coach_career_data_stored_raw(self):
        call_command('sync_apifootball', 'coachs', '--competitions', 'PL', '--seasons', '2024')
        coach = Coach.objects.get(api_id=1001)
        self.assertEqual(coach.career_data, self.coach_entry['career'])

    def test_rerun_updates_not_duplicates(self):
        call_command('sync_apifootball', 'coachs', '--competitions', 'PL', '--seasons', '2024')
        call_command('sync_apifootball', 'coachs', '--competitions', 'PL', '--seasons', '2024')
        self.assertEqual(Coach.objects.filter(api_id=1001).count(), 1)


class SyncCoachsBudgetExhaustionTest(TestCase):
    """`coachs` action: DailyQuotaExhausted raised by get_coach_by_team
    halts the run cleanly without propagating -- no ApiFootballSyncState
    checkpoint is written (same no-checkpoint rationale as `run_standings`/
    `run_team_stats`, this is a cheap per-team request safe to just re-run)."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_coach_by_team.side_effect = DailyQuotaExhausted('quota exhausted')

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        Match.objects.create(
            api_id=555, competition=self.competition, season=2024,
            home_team=home, away_team=away, status='FINISHED',
            utc_date=timezone.now(),
        )

    def test_does_not_propagate_exception(self):
        call_command('sync_apifootball', 'coachs', '--competitions', 'PL', '--seasons', '2024')

    def test_no_coach_created(self):
        call_command('sync_apifootball', 'coachs', '--competitions', 'PL', '--seasons', '2024')
        self.assertEqual(Coach.objects.count(), 0)


class ApiFootballParseCoachEntryTest(TestCase):
    """APIFootball.parse_coach_entry (roadmap gap #7): direct unit test, no
    mocking. tenure_start_date is derived from the career entry with
    end=None (active stint at the current team). If more than one entry has
    end=None (inconsistent API data), the first one found wins without
    raising."""

    def test_derives_tenure_start_date_from_active_career_entry(self):
        entry = {
            'id': 1001,
            'name': 'Test Coach',
            'nationality': 'Argentina',
            'birth': {'date': '1975-05-01'},
            'photo': 'https://example.com/coach.png',
            'team': {'id': 33, 'name': 'Home'},
            'career': [
                {'team': {'id': 33, 'name': 'Home'}, 'start': '2016-07-01', 'end': None},
                {'team': {'id': 99, 'name': 'Old Team'}, 'start': '2008-06-01', 'end': '2012-06-30'},
            ],
        }
        fields = APIFootball.parse_coach_entry(entry)
        self.assertEqual(fields['tenure_start_date'], '2016-07-01')
        self.assertEqual(fields['api_id'], 1001)
        self.assertEqual(fields['team_api_id'], 33)
        self.assertEqual(fields['career_data'], entry['career'])

    def test_multiple_active_career_entries_takes_first_without_crashing(self):
        entry = {
            'id': 1002,
            'name': 'Inconsistent Coach',
            'career': [
                {'team': {'id': 33}, 'start': '2016-07-01', 'end': None},
                {'team': {'id': 99}, 'start': '2020-01-01', 'end': None},
            ],
        }
        fields = APIFootball.parse_coach_entry(entry)
        self.assertEqual(fields['tenure_start_date'], '2016-07-01')

    def test_no_active_career_entry_gives_none_tenure_start_date(self):
        entry = {
            'id': 1003,
            'name': 'Retired Coach',
            'career': [
                {'team': {'id': 99}, 'start': '2008-06-01', 'end': '2012-06-30'},
            ],
        }
        fields = APIFootball.parse_coach_entry(entry)
        self.assertIsNone(fields['tenure_start_date'])


# ============================================================================
# `venue` action (roadmap gap #6, architecture/roadmap-api-football-
# endpoints): per-team sync of the `venue` object nested in /teams (NOT
# /venues, which has no `team` filter), upserting the `venue_*` fields
# directly on Team. Same per-team, no-checkpoint shape as
# `run_team_stats`/`run_coachs`.
# ============================================================================


class SyncVenueActionTest(TestCase):
    """`venue` action: for each team with at least one Match in the given
    competition+season, calls get_team_venue(team.api_id) and upserts the
    `venue_*` fields on that Team row. Uses the REAL
    APIFootball.parse_venue_entry (not mocked) so this also covers the
    parsing integration end-to-end; parse_venue_entry itself is additionally
    unit-tested in isolation below (ApiFootballParseVenueEntryTest)."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.parse_venue_entry = APIFootball.parse_venue_entry

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        self.home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        self.away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        Match.objects.create(
            api_id=555, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=timezone.now(),
        )

        self.venue_raw = {
            'id': 556,
            'name': 'Old Trafford',
            'address': 'Sir Matt Busby Way',
            'city': 'Manchester',
            'capacity': 76212,
            'surface': 'grass',
            'image': 'https://example.com/venue.png',
        }

        def get_team_venue_side_effect(team_id):
            if team_id == 33:
                return self.venue_raw
            return None

        self.mock_api.get_team_venue.side_effect = get_team_venue_side_effect

    def test_calls_get_team_venue_for_each_team_with_matches(self):
        call_command('sync_apifootball', 'venue', '--competitions', 'PL', '--seasons', '2024')
        called_team_ids = {call.args[0] for call in self.mock_api.get_team_venue.call_args_list}
        self.assertEqual(called_team_ids, {33, 34})

    def test_upserts_venue_fields_on_team(self):
        call_command('sync_apifootball', 'venue', '--competitions', 'PL', '--seasons', '2024')
        self.home.refresh_from_db()
        self.assertEqual(self.home.venue_api_id, 556)
        self.assertEqual(self.home.venue_name, 'Old Trafford')
        self.assertEqual(self.home.venue_address, 'Sir Matt Busby Way')
        self.assertEqual(self.home.venue_city, 'Manchester')
        self.assertEqual(self.home.venue_capacity, 76212)
        self.assertEqual(self.home.venue_surface, 'grass')
        self.assertEqual(self.home.venue_image, 'https://example.com/venue.png')
        self.assertIsNotNone(self.home.venue_synced_at)

    def test_team_with_no_venue_data_is_skipped(self):
        call_command('sync_apifootball', 'venue', '--competitions', 'PL', '--seasons', '2024')
        self.away.refresh_from_db()
        self.assertIsNone(self.away.venue_api_id)
        self.assertIsNone(self.away.venue_synced_at)

    def test_rerun_updates_not_duplicates(self):
        call_command('sync_apifootball', 'venue', '--competitions', 'PL', '--seasons', '2024')
        call_command('sync_apifootball', 'venue', '--competitions', 'PL', '--seasons', '2024')
        self.assertEqual(Team.objects.filter(venue_api_id=556).count(), 1)


class SyncVenueBudgetExhaustionTest(TestCase):
    """`venue` action: DailyQuotaExhausted raised by get_team_venue halts
    the run cleanly without propagating -- no ApiFootballSyncState
    checkpoint is written (same no-checkpoint rationale as `run_standings`/
    `run_team_stats`/`run_coachs`, this is a cheap per-team request safe to
    just re-run)."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_team_venue.side_effect = DailyQuotaExhausted('quota exhausted')

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        Match.objects.create(
            api_id=555, competition=self.competition, season=2024,
            home_team=home, away_team=away, status='FINISHED',
            utc_date=timezone.now(),
        )

    def test_does_not_propagate_exception(self):
        call_command('sync_apifootball', 'venue', '--competitions', 'PL', '--seasons', '2024')

    def test_no_venue_data_written(self):
        call_command('sync_apifootball', 'venue', '--competitions', 'PL', '--seasons', '2024')
        self.assertEqual(Team.objects.filter(venue_api_id__isnull=False).count(), 0)


class ApiFootballParseVenueEntryTest(TestCase):
    """APIFootball.parse_venue_entry (roadmap gap #6): direct unit test, no
    mocking."""

    def test_maps_venue_fields(self):
        venue = {
            'id': 556,
            'name': 'Old Trafford',
            'address': 'Sir Matt Busby Way',
            'city': 'Manchester',
            'capacity': 76212,
            'surface': 'grass',
            'image': 'https://example.com/venue.png',
        }
        fields = APIFootball.parse_venue_entry(venue)
        self.assertEqual(fields, {
            'venue_api_id': 556,
            'venue_name': 'Old Trafford',
            'venue_address': 'Sir Matt Busby Way',
            'venue_city': 'Manchester',
            'venue_capacity': 76212,
            'venue_surface': 'grass',
            'venue_image': 'https://example.com/venue.png',
        })

    def test_none_venue_returns_empty_dict(self):
        self.assertEqual(APIFootball.parse_venue_entry(None), {})

    def test_empty_dict_venue_returns_empty_dict(self):
        self.assertEqual(APIFootball.parse_venue_entry({}), {})


# ============================================================================
# sdd/value-bets-corners-shots PR1: `Corners Over Under` parsing in
# APIFootball.parse_fixture_odds -- joint (both-book) line selection lives
# here (design D2/D3); the distance-1.0 bound is enforced later by the
# resolver (design D5), not the parser.
# ============================================================================


class ParseFixtureOddsCornersTest(TestCase):
    """APIFootball.parse_fixture_odds -- 'Corners Over Under' ladder
    intersection across Bet365/Pinnacle, half-line-only admission, and
    exact-model-line preference (design D2/D3)."""

    @staticmethod
    def _corners_bet(values):
        return {'id': 45, 'name': 'Corners Over Under', 'values': values}

    @staticmethod
    def _value(side, line, odd):
        return {'value': f'{side} {line}', 'odd': odd}

    def _odds_data(self, b365_values=None, pinnacle_values=None):
        bookmakers = []
        if b365_values is not None:
            bookmakers.append({'id': 8, 'name': 'Bet365', 'bets': [self._corners_bet(b365_values)]})
        if pinnacle_values is not None:
            bookmakers.append({'id': 4, 'name': 'Pinnacle', 'bets': [self._corners_bet(pinnacle_values)]})
        return [{'fixture': {'id': 1}, 'update': '2026-07-30T10:00:00+00:00', 'bookmakers': bookmakers}]

    def test_ladder_intersection_picks_shared_line(self):
        # Bet365 only offers 8.5 (full) besides 9.5; Pinnacle only offers
        # 8.5 (full) besides a whole-number line -- the ONLY shared
        # half-line is 8.5, proving intersection (not per-book choice) wins.
        odds_data = self._odds_data(
            b365_values=[
                self._value('Over', '8.5', '1.90'), self._value('Under', '8.5', '1.90'),
                self._value('Over', '9.5', '1.95'), self._value('Under', '9.5', '1.85'),
            ],
            pinnacle_values=[
                self._value('Over', '8.5', '1.92'), self._value('Under', '8.5', '1.88'),
                self._value('Over', '11', '2.00'), self._value('Under', '11', '1.80'),
            ],
        )
        fields = APIFootball.parse_fixture_odds(odds_data)
        self.assertEqual(fields['corners_line'], 8.5)
        self.assertEqual(fields['b365_corners_over'], 1.90)
        self.assertEqual(fields['b365_corners_under'], 1.90)
        self.assertEqual(fields['pinnacle_corners_over'], 1.92)
        self.assertEqual(fields['pinnacle_corners_under'], 1.88)

    def test_whole_number_line_dropped_leaves_no_intersection(self):
        # Both books share ONLY a whole-number line (10) -- D3 excludes
        # whole lines from the ladder entirely, so no shared half-line
        # survives and corners_line must stay None.
        odds_data = self._odds_data(
            b365_values=[self._value('Over', '10', '1.90'), self._value('Under', '10', '1.90')],
            pinnacle_values=[self._value('Over', '10', '1.92'), self._value('Under', '10', '1.88')],
        )
        fields = APIFootball.parse_fixture_odds(odds_data)
        self.assertIsNone(fields['corners_line'])
        self.assertIsNone(fields['b365_corners_over'])
        self.assertIsNone(fields['pinnacle_corners_over'])

    def test_exact_model_line_preferred_over_approximate(self):
        # Both books offer a full 8.5 AND a full 9.5 line -- 9.5 is an
        # exact model line (distance 0) so it must be preferred over 8.5
        # (distance 1.0), even though 8.5 is also a valid shared candidate.
        odds_data = self._odds_data(
            b365_values=[
                self._value('Over', '8.5', '1.90'), self._value('Under', '8.5', '1.90'),
                self._value('Over', '9.5', '1.95'), self._value('Under', '9.5', '1.85'),
            ],
            pinnacle_values=[
                self._value('Over', '8.5', '1.92'), self._value('Under', '8.5', '1.88'),
                self._value('Over', '9.5', '1.97'), self._value('Under', '9.5', '1.83'),
            ],
        )
        fields = APIFootball.parse_fixture_odds(odds_data)
        self.assertEqual(fields['corners_line'], 9.5)

    def test_one_book_only_leaves_corners_fields_none(self):
        # Pinnacle has no 'Corners Over Under' bet at all for this fixture
        # -- a single book can never populate corners_line (D2: joint
        # selection requires BOTH books).
        odds_data = self._odds_data(
            b365_values=[self._value('Over', '9.5', '1.95'), self._value('Under', '9.5', '1.85')],
            pinnacle_values=None,
        )
        fields = APIFootball.parse_fixture_odds(odds_data)
        self.assertIsNone(fields['corners_line'])
        self.assertIsNone(fields['b365_corners_over'])
        self.assertIsNone(fields['pinnacle_corners_over'])
        self.assertIsNone(fields['pinnacle_corners_under'])

    def test_line_missing_one_side_excluded_from_ladder(self):
        # Bet365's 9.5 line has NO 'Under' value (incomplete) -- it must be
        # excluded from Bet365's ladder, so the shared line falls back to
        # the only fully-priced-by-both line, 10.5.
        odds_data = self._odds_data(
            b365_values=[
                self._value('Over', '9.5', '1.95'),
                self._value('Over', '10.5', '2.05'), self._value('Under', '10.5', '1.75'),
            ],
            pinnacle_values=[
                self._value('Over', '9.5', '1.97'), self._value('Under', '9.5', '1.83'),
                self._value('Over', '10.5', '2.08'), self._value('Under', '10.5', '1.73'),
            ],
        )
        fields = APIFootball.parse_fixture_odds(odds_data)
        self.assertEqual(fields['corners_line'], 10.5)

    def test_corners_bet_type_absent_leaves_corners_fields_none(self):
        # Both books are present and priced (e.g. Match Winner), but neither
        # offers a 'Corners Over Under' bet at all -- distinct from
        # test_one_book_only_leaves_corners_fields_none, which omits an
        # entire bookmaker rather than just the corners bet type from a
        # present bookmaker.
        odds_data = [{
            'fixture': {'id': 1}, 'update': '2026-07-30T10:00:00+00:00',
            'bookmakers': [
                {'id': 8, 'name': 'Bet365', 'bets': [
                    {'id': 1, 'name': 'Match Winner', 'values': [
                        {'value': 'Home', 'odd': '1.80'},
                        {'value': 'Draw', 'odd': '3.50'},
                        {'value': 'Away', 'odd': '4.20'},
                    ]},
                ]},
                {'id': 4, 'name': 'Pinnacle', 'bets': [
                    {'id': 1, 'name': 'Match Winner', 'values': [
                        {'value': 'Home', 'odd': '1.82'},
                        {'value': 'Draw', 'odd': '3.55'},
                        {'value': 'Away', 'odd': '4.10'},
                    ]},
                ]},
            ],
        }]
        fields = APIFootball.parse_fixture_odds(odds_data)
        self.assertIsNone(fields['corners_line'])
        self.assertIsNone(fields['b365_corners_over'])
        self.assertIsNone(fields['pinnacle_corners_over'])
        # Sanity: bookmakers were present and processed (not skipped
        # entirely) -- 1X2 parsed fine, only corners is absent.
        self.assertEqual(fields['b365_home'], 1.80)
        self.assertEqual(fields['pinnacle_home'], 1.82)

    def test_string_odds_cast_to_float(self):
        odds_data = self._odds_data(
            b365_values=[self._value('Over', '9.5', '1.95'), self._value('Under', '9.5', '1.85')],
            pinnacle_values=[self._value('Over', '9.5', '1.97'), self._value('Under', '9.5', '1.83')],
        )
        fields = APIFootball.parse_fixture_odds(odds_data)
        self.assertIsInstance(fields['b365_corners_over'], float)
        self.assertIsInstance(fields['pinnacle_corners_under'], float)


# ============================================================================
# `injuries` action (sdd/match-injuries-panel, design D1/D2): fetches
# /injuries only for SCHEDULED matches inside a pre-kickoff window, refreshed
# on a TTL -- FINISHED matches are already covered by `run_detail` (design
# D1), so this action never touches them.
# ============================================================================


class MatchInjuriesSyncedAtFieldTest(TestCase):
    """Match.injuries_synced_at: nullable sentinel for run_injuries refresh
    (design D1/D2) -- mirrors odds_synced_at."""

    def test_field_exists_with_expected_constraints(self):
        field = Match._meta.get_field('injuries_synced_at')
        self.assertEqual(field.get_internal_type(), 'DateTimeField')
        self.assertTrue(field.null)
        self.assertTrue(field.blank)


class SyncInjuriesActionTest(TestCase):
    """`injuries` action (design D1/D2): fetches /injuries only for
    SCHEDULED matches inside INJURIES_LOOKAHEAD_DAYS whose
    injuries_synced_at is null or older than INJURIES_REFRESH_TTL_HOURS.
    FINISHED matches are covered by `run_detail` already (design D1) and
    are never fetched here."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_fixture_injuries.return_value = []

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        self.home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        self.away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        now = timezone.now()

        # SCHEDULED, within lookahead window, never synced -- fetched.
        self.pending = Match.objects.create(
            api_id=1, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='SCHEDULED',
            utc_date=now + timedelta(days=1),
        )
        # FINISHED, within window -- run_detail already covers it, skipped.
        Match.objects.create(
            api_id=2, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=now + timedelta(days=1),
        )
        # SCHEDULED but beyond the lookahead window -- skipped.
        Match.objects.create(
            api_id=3, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='SCHEDULED',
            utc_date=now + timedelta(days=10),
        )
        # SCHEDULED, in window, but synced within the TTL -- skipped.
        Match.objects.create(
            api_id=4, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='SCHEDULED',
            utc_date=now + timedelta(days=1),
            injuries_synced_at=now - timedelta(hours=1),
        )
        # SCHEDULED but already in the past -- skipped.
        Match.objects.create(
            api_id=5, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='SCHEDULED',
            utc_date=now - timedelta(hours=1),
        )
        # SCHEDULED, in window, synced past the TTL -- refetched.
        self.stale = Match.objects.create(
            api_id=6, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='SCHEDULED',
            utc_date=now + timedelta(days=1),
            injuries_synced_at=now - timedelta(hours=7),
        )

    def test_only_pending_or_stale_in_window_fixtures_fetched(self):
        call_command('sync_apifootball', 'injuries', '--competitions', 'PL', '--seasons', '2024')
        fetched_ids = {call.args[0] for call in self.mock_api.get_fixture_injuries.call_args_list}
        self.assertEqual(fetched_ids, {1, 6})

    def test_writes_injuries_data_and_synced_at(self):
        call_command('sync_apifootball', 'injuries', '--competitions', 'PL', '--seasons', '2024')
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.injuries_data, [])
        self.assertIsNotNone(self.pending.injuries_synced_at)

    def test_dry_run_makes_no_requests(self):
        call_command(
            'sync_apifootball', 'injuries', '--competitions', 'PL', '--seasons', '2024',
            '--dry-run',
        )
        self.mock_api.get_fixture_injuries.assert_not_called()

    def test_none_response_stored_as_empty_list_not_null(self):
        # get_fixture_injuries returns None (its real contract) when the API
        # reports zero results -- must be normalized to [] so the match
        # stays queryable as "confirmed zero injuries" instead of dropping
        # out of normalize_match_injuries's injuries_data__isnull=False scope.
        self.mock_api.get_fixture_injuries.return_value = None
        call_command('sync_apifootball', 'injuries', '--competitions', 'PL', '--seasons', '2024')
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.injuries_data, [])
        self.assertIsNotNone(self.pending.injuries_synced_at)


class SyncOddsRetryWindowTest(TestCase):
    """`odds` action retry window (fix for matches permanently stuck
    without odds): a never-synced match is always attempted, but a match
    whose last attempt came back empty (`odds_data=None`) is only retried
    within ODDS_LOOKAHEAD_DAYS of kickoff and after ODDS_REFRESH_TTL_HOURS,
    mirroring the injuries action's bounded-retry shape."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_fixture_odds.return_value = None

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        self.home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        self.away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        now = timezone.now()

        # Never synced, far from kickoff -- still attempted (unchanged first-attempt behavior).
        self.never_synced_far = Match.objects.create(
            api_id=1, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='SCHEDULED',
            utc_date=now + timedelta(days=30),
        )
        # Empty result, in lookahead window, past TTL -- retried.
        self.stale_in_window = Match.objects.create(
            api_id=2, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='SCHEDULED',
            utc_date=now + timedelta(days=1),
            odds_data=None, odds_synced_at=now - timedelta(hours=7),
        )
        # Empty result, in lookahead window, within TTL -- skipped.
        Match.objects.create(
            api_id=3, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='SCHEDULED',
            utc_date=now + timedelta(days=1),
            odds_data=None, odds_synced_at=now - timedelta(hours=1),
        )
        # Empty result, past TTL, but beyond lookahead window -- skipped.
        Match.objects.create(
            api_id=4, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='SCHEDULED',
            utc_date=now + timedelta(days=30),
            odds_data=None, odds_synced_at=now - timedelta(hours=7),
        )
        # Already has real odds_data, past TTL -- not empty, skipped (no re-fetch of successes).
        Match.objects.create(
            api_id=5, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='SCHEDULED',
            utc_date=now + timedelta(days=1),
            odds_data=[{'bookmakers': []}], odds_synced_at=now - timedelta(hours=7),
        )

    def test_only_never_synced_and_stale_in_window_fetched(self):
        call_command('sync_apifootball', 'odds', '--competitions', 'PL', '--seasons', '2024')
        fetched_ids = {call.args[0] for call in self.mock_api.get_fixture_odds.call_args_list}
        self.assertEqual(fetched_ids, {1, 2})

    def test_retried_match_gets_fresh_synced_at(self):
        old_synced_at = self.stale_in_window.odds_synced_at
        call_command('sync_apifootball', 'odds', '--competitions', 'PL', '--seasons', '2024')
        self.stale_in_window.refresh_from_db()
        self.assertGreater(self.stale_in_window.odds_synced_at, old_synced_at)


class SyncInjuriesBudgetExhaustionTest(TestCase):
    """`injuries` action: DailyQuotaExhausted raised by get_fixture_injuries
    on the second match halts the run cleanly -- the first match keeps its
    injuries_synced_at sentinel, the second is left untouched, same
    per-match catch shape as `run_odds`."""

    def setUp(self):
        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_apifootball.APIFootball'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.LEAGUE_MAP = {'PL': 39}
        self.mock_api.get_fixture_injuries.side_effect = [
            [], DailyQuotaExhausted('quota exhausted'),
        ]

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        now = timezone.now()
        self.match1 = Match.objects.create(
            api_id=555, competition=self.competition, season=2024,
            home_team=home, away_team=away, status='SCHEDULED',
            utc_date=now + timedelta(days=1),
        )
        self.match2 = Match.objects.create(
            api_id=556, competition=self.competition, season=2024,
            home_team=home, away_team=away, status='SCHEDULED',
            utc_date=now + timedelta(days=1),
        )

    def test_does_not_propagate_exception(self):
        call_command('sync_apifootball', 'injuries', '--competitions', 'PL', '--seasons', '2024')

    def test_first_match_synced_second_not(self):
        call_command('sync_apifootball', 'injuries', '--competitions', 'PL', '--seasons', '2024')

        self.match1.refresh_from_db()
        self.match2.refresh_from_db()
        self.assertIsNotNone(self.match1.injuries_synced_at)
        self.assertIsNone(self.match2.injuries_synced_at)


# ============================================================================
# normalize_match_injuries refresh-aware rewrite (sdd/match-injuries-panel
# design D3): per-match atomic delete+recreate keyed on
# (match, player_name, team), reprocessing SCHEDULED matches every run
# (not skip-if-present, unlike FINISHED matches which stay skip-if-present),
# plus an empty-response guard against wiping a good list on a transient
# blank payload.
# ============================================================================


def _injuries_entry(player_api_id, player_name, team_api_id, injury_type='Missing Fixture', reason='Muscle Injury'):
    return {
        'player': {'id': player_api_id, 'name': player_name, 'type': injury_type, 'reason': reason},
        'team': {'id': team_api_id},
    }


class NormalizeMatchInjuriesScopeTest(TestCase):
    """design D3 'Pending scope': a FINISHED match with existing MatchInjury
    rows is skipped without --force (historical, immutable); a SCHEDULED
    match with existing rows is reprocessed every run (few, actively
    changing pre-kickoff)."""

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        self.home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        self.away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')

        self.finished = Match.objects.create(
            api_id=701, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=timezone.now() - timedelta(days=1),
            injuries_data=[_injuries_entry(9001, 'New Absentee', 33)],
        )
        MatchInjury.objects.create(
            match=self.finished, team=self.home, player_name='Stale Existing', injury_type='Missing Fixture',
        )

        self.scheduled = Match.objects.create(
            api_id=702, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='SCHEDULED',
            utc_date=timezone.now() + timedelta(days=1),
            injuries_data=[_injuries_entry(9002, 'New Absentee 2', 33)],
        )
        MatchInjury.objects.create(
            match=self.scheduled, team=self.home, player_name='Stale Existing 2', injury_type='Missing Fixture',
        )

    def test_finished_match_with_rows_is_skipped_without_force(self):
        call_command('normalize_match_injuries')

        names = set(MatchInjury.objects.filter(match=self.finished).values_list('player_name', flat=True))
        self.assertEqual(names, {'Stale Existing'})

    def test_scheduled_match_with_rows_is_reprocessed(self):
        call_command('normalize_match_injuries')

        names = set(MatchInjury.objects.filter(match=self.scheduled).values_list('player_name', flat=True))
        self.assertEqual(names, {'New Absentee 2'})


class NormalizeMatchInjuriesRefreshTest(TestCase):
    """design D3: normalize is refresh-aware -- a second run with a changed
    payload adds new absentees and removes recovered ones, without
    duplicates or unique_together violations, for a still-SCHEDULED
    match."""

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        self.home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        self.away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        self.match = Match.objects.create(
            api_id=703, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='SCHEDULED',
            utc_date=timezone.now() + timedelta(days=1),
            injuries_data=[
                _injuries_entry(9101, 'Player One', 33),
                _injuries_entry(9102, 'Player Two', 33),
            ],
        )

    def test_second_run_adds_new_and_removes_recovered_without_duplicates(self):
        call_command('normalize_match_injuries')
        first_names = set(MatchInjury.objects.filter(match=self.match).values_list('player_name', flat=True))
        self.assertEqual(first_names, {'Player One', 'Player Two'})

        self.match.injuries_data = [
            _injuries_entry(9102, 'Player Two', 33),    # still out
            _injuries_entry(9103, 'Player Three', 33),  # newly out
        ]
        self.match.save()

        call_command('normalize_match_injuries')

        rows = MatchInjury.objects.filter(match=self.match)
        self.assertEqual(rows.count(), 2)
        self.assertEqual(
            set(rows.values_list('player_name', flat=True)),
            {'Player Two', 'Player Three'},
        )

    def test_all_absentees_recovered_refresh_regression(self):
        # Regression for the sync-side None->[] fix: once
        # get_fixture_injuries's zero-result None is normalized to [] and
        # stored, a match whose absentees all recovered should reach
        # normalize_match_injuries as injuries_data=[] (not None, which
        # used to drop it out of the injuries_data__isnull=False pending
        # scope entirely and leave the stale rows forever).
        call_command('normalize_match_injuries')
        self.assertEqual(MatchInjury.objects.filter(match=self.match).count(), 2)

        self.match.injuries_data = []
        self.match.save()

        call_command('normalize_match_injuries')

        # NOTE: the existing empty-response guard (design D3) treats this
        # exact state -- objs empty, rows already exist -- as a possible
        # transient failure and preserves the stale rows rather than
        # deleting them; it does not distinguish "confirmed zero" from
        # "transient blank payload". So the stale rows remain here.
        self.assertEqual(
            set(MatchInjury.objects.filter(match=self.match).values_list('player_name', flat=True)),
            {'Player One', 'Player Two'},
        )


class NormalizeMatchInjuriesEmptyGuardTest(TestCase):
    """design D3 empty-response guard: a transient empty injuries_data
    payload against a match that already has rows must NOT wipe them (a
    stale absence list is safer than hiding a real one for a betting
    signal) -- but --force still clears, for genuine data corrections."""

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        self.home = Team.objects.create(api_id=33, name='Home', short_name='Home', tla='HOM')
        self.away = Team.objects.create(api_id=34, name='Away', short_name='Away', tla='AWY')
        self.match = Match.objects.create(
            api_id=704, competition=self.competition, season=2024,
            home_team=self.home, away_team=self.away, status='SCHEDULED',
            utc_date=timezone.now() + timedelta(days=1),
            injuries_data=[],
        )
        MatchInjury.objects.create(
            match=self.match, team=self.home, player_name='Existing Absentee', injury_type='Missing Fixture',
        )

    def test_empty_payload_preserves_existing_rows_without_force(self):
        call_command('normalize_match_injuries')

        names = set(MatchInjury.objects.filter(match=self.match).values_list('player_name', flat=True))
        self.assertEqual(names, {'Existing Absentee'})

    def test_force_still_clears_on_empty_payload(self):
        call_command('normalize_match_injuries', '--force')

        self.assertFalse(MatchInjury.objects.filter(match=self.match).exists())


# ============================================================================
# complement_sofascore (design ADR-5): fills the SofaScore-only complement
# fields (Match.shotmap_data/momentum_graph/best_players,
# MatchPlayerStats.rating/xg/xa) onto Match rows already fully synced from
# API-Football. SofascoreAPI is mocked throughout -- no real Playwright/
# network calls, same principle as the sync_apifootball tests mocking
# APIFootball, adapted for SofascoreAPI's async methods via mock.AsyncMock.
# ============================================================================

def _sofa_match(event_id, home_name, away_name, dt, home_id=9001, away_id=9002):
    """Build a SofaScore get_season_matches()-shaped entry (see
    SofascoreAPI.get_season_matches / import_sofascore_complete.extract_match_data
    for the confirmed real shape: id/homeTeam.name/homeTeam.id/awayTeam.name/
    awayTeam.id/startTimestamp)."""
    return {
        'id': event_id,
        'homeTeam': {'id': home_id, 'name': home_name},
        'awayTeam': {'id': away_id, 'name': away_name},
        'startTimestamp': int(dt.timestamp()),
        'status': {'type': 'finished'},
    }


def _lineup_entry(player_id, name, rating=None, xg=None, xa=None):
    stats = {}
    if rating is not None:
        stats['rating'] = rating
    if xg is not None:
        stats['expectedGoals'] = xg
    if xa is not None:
        stats['expectedAssists'] = xa
    return {'player': {'id': player_id, 'name': name}, 'statistics': stats}


class ComplementSofascoreArgsTest(TestCase):
    """--seasons is required (mirrors ParseSeasonsInvalidInputTest /
    SyncApifootballCommandArgsTest style for sync_apifootball)."""

    def test_missing_seasons_raises_command_error(self):
        with self.assertRaises(CommandError):
            call_command('complement_sofascore', '--competitions', 'PL')

    def test_invalid_season_value_raises_command_error(self):
        with self.assertRaises(CommandError):
            call_command('complement_sofascore', '--competitions', 'PL', '--seasons', 'notanint')


class ComplementSofascoreTestBase(TransactionTestCase):
    """Shared setUp: mocks SofascoreAPI and pins SOFASCORE_TOURNAMENT_IDS/
    SOFASCORE_SEASON_IDS to a small deterministic PL/2025 pair -- reused
    directly from import_sofascore_complete.py (design decision: referenced
    via module attribute access, `sofascore_legacy.SOFASCORE_TOURNAMENT_IDS`,
    rather than copied by value into complement_sofascore's own namespace via
    `from x import Y`, precisely so tests can mock.patch.dict them without
    depending on the real IDS_SOFASCORE.json contents on disk).

    `TransactionTestCase` (not `TestCase`, same rationale as
    `ResetDatabaseBackupTest` above) is required here: the command wraps its
    ORM calls in `sync_to_async`, which runs them on a worker thread with
    its own SQLite connection -- under plain `TestCase`'s single
    test-wrapping transaction, that second connection deadlocks against the
    main thread's open transaction ("database table is locked")."""

    def setUp(self):
        self.tournament_patcher = mock.patch.dict(
            'predictions.management.commands.import_sofascore_complete.SOFASCORE_TOURNAMENT_IDS',
            {'PL': 17}, clear=True,
        )
        self.tournament_patcher.start()
        self.addCleanup(self.tournament_patcher.stop)

        self.season_patcher = mock.patch.dict(
            'predictions.management.commands.import_sofascore_complete.SOFASCORE_SEASON_IDS',
            {'PL': {2025: 76986}}, clear=True,
        )
        self.season_patcher.start()
        self.addCleanup(self.season_patcher.stop)

        self.api_patcher = mock.patch(
            'predictions.management.commands.complement_sofascore.SofascoreAPI'
        )
        mock_api_class = self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)
        self.mock_api = mock_api_class.return_value
        self.mock_api.close = mock.AsyncMock(return_value=None)
        self.mock_api.get_season_matches = mock.AsyncMock(return_value=[])
        self.mock_api.get_match_graph = mock.AsyncMock(return_value=None)
        self.mock_api.get_match_shotmap = mock.AsyncMock(return_value=None)
        self.mock_api.get_match_best_players = mock.AsyncMock(return_value=None)
        self.mock_api.get_partido_lineups = mock.AsyncMock(return_value=None)

        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        self.home = Team.objects.create(api_id=33, name='Manchester City', short_name='Man City', tla='MCI')
        self.away = Team.objects.create(api_id=34, name='Liverpool', short_name='Liverpool', tla='LIV')


class ComplementSofascoreLinkingTest(ComplementSofascoreTestBase):
    """Confident fuzzy date+team-name match: links sofascore_event_id +
    Team.sofascore_id, and writes momentum/shotmap/best_players +
    MatchPlayerStats.rating/xg/xa from the mocked lineup payload."""

    def setUp(self):
        super().setUp()
        self.match = Match.objects.create(
            api_id=555, competition=self.competition, season=2025,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=timezone.now(),
        )
        self.player = Player.objects.create(name='Erling Haaland', short_name='Haaland', position='FW')
        self.mps = MatchPlayerStats.objects.create(
            match=self.match, player=self.player, team=self.home,
        )

        self.mock_api.get_season_matches.return_value = [
            _sofa_match(777, 'Manchester City', 'Liverpool', self.match.utc_date),
        ]
        self.mock_api.get_match_graph.return_value = {'graphPoints': [{'minute': 1, 'value': 0.2}]}
        self.mock_api.get_match_shotmap.return_value = {'shotmap': [{'x': 10, 'y': 20}]}
        self.mock_api.get_match_best_players.return_value = {'bestHome': {'id': 1}}
        self.mock_api.get_partido_lineups.return_value = {
            'home': {'players': [_lineup_entry(1, 'Erling Haaland', rating=8.5, xg=1.2, xa=0.3)], 'substitutes': []},
            'away': {'players': [], 'substitutes': []},
        }

    def test_links_sofascore_event_id(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.match.refresh_from_db()
        self.assertEqual(self.match.sofascore_event_id, 777)

    def test_links_team_sofascore_ids(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.home.refresh_from_db()
        self.away.refresh_from_db()
        self.assertEqual(self.home.sofascore_id, 9001)
        self.assertEqual(self.away.sofascore_id, 9002)

    def test_writes_complement_json_fields(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.match.refresh_from_db()
        self.assertEqual(self.match.momentum_graph, {'graphPoints': [{'minute': 1, 'value': 0.2}]})
        self.assertEqual(self.match.shotmap_data, {'shotmap': [{'x': 10, 'y': 20}]})
        self.assertEqual(self.match.best_players, {'bestHome': {'id': 1}})

    def test_fills_match_player_stats(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.mps.refresh_from_db()
        self.assertEqual(self.mps.rating, 8.5)
        self.assertEqual(self.mps.xg, 1.2)
        self.assertEqual(self.mps.xa, 0.3)

    def test_fetches_stats_for_the_linked_event_id(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.mock_api.get_match_graph.assert_called_once_with(777)
        self.mock_api.get_match_shotmap.assert_called_once_with(777)
        self.mock_api.get_match_best_players.assert_called_once_with(777)
        self.mock_api.get_partido_lineups.assert_called_once_with(777)


class ComplementSofascoreEnrichErrorTest(ComplementSofascoreTestBase):
    """Regression coverage for a real crash found running the live 2025
    backfill: SofaScore returning a 404 for one match's momentum-graph
    endpoint (no data available for that specific match) propagated an
    unhandled exception out of asyncio.run and killed the whole multi-hour
    batch process, losing every match still queued after it. A single
    match's enrichment failing must be logged and skipped, not fatal."""

    def setUp(self):
        super().setUp()
        self.match = Match.objects.create(
            api_id=555, competition=self.competition, season=2025,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=timezone.now(),
        )
        self.other_home = Team.objects.create(api_id=35, name='Arsenal', short_name='Arsenal', tla='ARS')
        self.other_away = Team.objects.create(api_id=36, name='Chelsea', short_name='Chelsea', tla='CHE')
        self.other_match = Match.objects.create(
            api_id=556, competition=self.competition, season=2025,
            home_team=self.other_home, away_team=self.other_away, status='FINISHED',
            utc_date=timezone.now(),
        )
        self.mock_api.get_season_matches.return_value = [
            _sofa_match(777, 'Manchester City', 'Liverpool', self.match.utc_date),
            _sofa_match(778, 'Arsenal', 'Chelsea', self.other_match.utc_date, home_id=9003, away_id=9004),
        ]
        self.mock_api.get_match_graph.side_effect = Exception('Failed to fetch /event/777/graph: 404')

    def test_command_does_not_crash(self):
        # Would raise and abort the whole run before this fix.
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')

    def test_failed_match_stays_linked_but_unenriched(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.match.refresh_from_db()
        self.assertEqual(self.match.sofascore_event_id, 777)
        self.assertIsNone(self.match.momentum_graph)

    def test_other_matches_still_process_after_one_fails(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.other_match.refresh_from_db()
        self.assertEqual(self.other_match.sofascore_event_id, 778)


class ComplementSofascoreNameMatchingTest(ComplementSofascoreTestBase):
    """Regression coverage for a real gap found running --dry-run against
    live SofaScore data for the full 2025 season: 106/1762 matches (3 teams,
    100% of their fixtures all season) failed to link purely because of
    name-string mismatches, not missing data --
    'Alaves' (DB) vs 'Deportivo Alavés' (SofaScore, accent) and
    'Rennes'/'Borussia Monchengladbach' (DB) vs 'Stade Rennais'/
    'Borussia M'gladbach' (SofaScore, different name entirely)."""

    def setUp(self):
        super().setUp()
        self.home.name = 'Alaves'
        self.home.save(update_fields=['name'])
        self.match = Match.objects.create(
            api_id=555, competition=self.competition, season=2025,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=timezone.now(),
        )

    def test_accent_only_difference_still_links(self):
        self.mock_api.get_season_matches.return_value = [
            _sofa_match(777, 'Deportivo Alavés', 'Liverpool', self.match.utc_date),
        ]
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.match.refresh_from_db()
        self.assertEqual(self.match.sofascore_event_id, 777)

    def test_known_alias_still_links(self):
        self.home.name = 'Borussia Monchengladbach'
        self.home.save(update_fields=['name'])
        self.mock_api.get_season_matches.return_value = [
            _sofa_match(777, "Borussia M'gladbach", 'Liverpool', self.match.utc_date),
        ]
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.match.refresh_from_db()
        self.assertEqual(self.match.sofascore_event_id, 777)

    def test_unrelated_name_still_rejected(self):
        """Guard against the alias/accent leniency swallowing genuinely
        wrong matches."""
        self.mock_api.get_season_matches.return_value = [
            _sofa_match(777, 'Totally Different FC', 'Liverpool', self.match.utc_date),
        ]
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.match.refresh_from_db()
        self.assertIsNone(self.match.sofascore_event_id)


class ComplementSofascoreAmbiguousMatchTest(ComplementSofascoreTestBase):
    """Two SofaScore candidates both score above threshold for the same
    Match (same date window, similar team names): never guess, skip and log
    both -- Match stays unlinked and no complement fields are written."""

    def setUp(self):
        super().setUp()
        self.match = Match.objects.create(
            api_id=555, competition=self.competition, season=2025,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=timezone.now(),
        )
        self.mock_api.get_season_matches.return_value = [
            _sofa_match(777, 'Manchester City', 'Liverpool', self.match.utc_date, home_id=1, away_id=2),
            _sofa_match(778, 'Manchester City', 'Liverpool', self.match.utc_date, home_id=3, away_id=4),
        ]

    def test_match_stays_unlinked(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.match.refresh_from_db()
        self.assertIsNone(self.match.sofascore_event_id)

    def test_no_complement_fetch_is_attempted(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.mock_api.get_match_graph.assert_not_called()


class ComplementSofascoreNoCandidateTest(ComplementSofascoreTestBase):
    """No SofaScore candidate clears the threshold (wrong team names): skip
    and log, never guess."""

    def setUp(self):
        super().setUp()
        self.match = Match.objects.create(
            api_id=555, competition=self.competition, season=2025,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=timezone.now(),
        )
        self.mock_api.get_season_matches.return_value = [
            _sofa_match(777, 'Totally Different FC', 'Another Club', self.match.utc_date),
        ]

    def test_match_stays_unlinked(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.match.refresh_from_db()
        self.assertIsNone(self.match.sofascore_event_id)


class ComplementSofascoreIdempotencyTest(ComplementSofascoreTestBase):
    """A Match already fully complete (sofascore_event_id + all three
    complement fields set) is excluded from the pending queryset --
    get_season_matches (and every per-match fetch) is never called, zero API
    calls on re-run without --force."""

    def setUp(self):
        super().setUp()
        self.match = Match.objects.create(
            api_id=555, competition=self.competition, season=2025,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=timezone.now(), sofascore_event_id=777,
            momentum_graph={'graphPoints': []}, shotmap_data={'shotmap': []},
            best_players={'bestHome': {}},
        )

    def test_zero_api_calls_on_rerun(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.mock_api.get_season_matches.assert_not_called()
        self.mock_api.get_match_graph.assert_not_called()
        self.mock_api.get_partido_lineups.assert_not_called()


class ComplementSofascoreFieldScopeTest(ComplementSofascoreTestBase):
    """Complement-only field scope (hard requirement from ADR-5): an
    existing non-null MatchPlayerStats.xg is never overwritten by SofaScore
    data; a null rating on the same row IS filled."""

    def setUp(self):
        super().setUp()
        self.match = Match.objects.create(
            api_id=555, competition=self.competition, season=2025,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=timezone.now(),
        )
        self.player = Player.objects.create(name='Erling Haaland', short_name='Haaland', position='FW')
        self.mps = MatchPlayerStats.objects.create(
            match=self.match, player=self.player, team=self.home,
            xg=2.0,  # already sourced from API-Football, must survive untouched
            rating=None,
        )
        self.mock_api.get_season_matches.return_value = [
            _sofa_match(777, 'Manchester City', 'Liverpool', self.match.utc_date),
        ]
        self.mock_api.get_partido_lineups.return_value = {
            'home': {'players': [_lineup_entry(1, 'Erling Haaland', rating=8.5, xg=1.2, xa=0.3)], 'substitutes': []},
            'away': {'players': [], 'substitutes': []},
        }

    def test_existing_non_null_xg_is_not_overwritten(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.mps.refresh_from_db()
        self.assertEqual(self.mps.xg, 2.0)

    def test_existing_null_rating_is_filled(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.mps.refresh_from_db()
        self.assertEqual(self.mps.rating, 8.5)


class ComplementSofascoreDryRunTest(ComplementSofascoreTestBase):
    """--dry-run: reports a confident candidate but makes zero DB writes and
    fetches no complement data."""

    def setUp(self):
        super().setUp()
        self.match = Match.objects.create(
            api_id=555, competition=self.competition, season=2025,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=timezone.now(),
        )
        self.mock_api.get_season_matches.return_value = [
            _sofa_match(777, 'Manchester City', 'Liverpool', self.match.utc_date),
        ]

    def test_makes_zero_writes(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025', '--dry-run')
        self.match.refresh_from_db()
        self.home.refresh_from_db()
        self.assertIsNone(self.match.sofascore_event_id)
        self.assertIsNone(self.match.momentum_graph)
        self.assertIsNone(self.home.sofascore_id)

    def test_fetches_no_complement_data(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025', '--dry-run')
        self.mock_api.get_match_graph.assert_not_called()
        self.mock_api.get_partido_lineups.assert_not_called()


class ComplementSofascorePendingFilterTest(ComplementSofascoreTestBase):
    """Only genuinely-missing matches (per the pending filter) are ever
    considered as linking candidates: a Match with sofascore_event_id still
    null but ALL THREE complement fields already non-null is excluded --
    it must never appear as a fuzzy-matching candidate, and a second, truly
    pending Match in the same pair is still processed normally."""

    def setUp(self):
        super().setUp()
        self.complete_but_unlinked = Match.objects.create(
            api_id=555, competition=self.competition, season=2025,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=timezone.now(),
            momentum_graph={'graphPoints': []}, shotmap_data={'shotmap': []},
            best_players={'bestHome': {}},
        )
        self.other_home = Team.objects.create(api_id=35, name='Arsenal', short_name='Arsenal', tla='ARS')
        self.other_away = Team.objects.create(api_id=36, name='Chelsea', short_name='Chelsea', tla='CHE')
        self.pending_match = Match.objects.create(
            api_id=556, competition=self.competition, season=2025,
            home_team=self.other_home, away_team=self.other_away, status='FINISHED',
            utc_date=timezone.now(),
        )
        self.mock_api.get_season_matches.return_value = [
            _sofa_match(778, 'Arsenal', 'Chelsea', self.pending_match.utc_date),
        ]

    def test_complete_unlinked_match_is_never_linked(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.complete_but_unlinked.refresh_from_db()
        self.assertIsNone(self.complete_but_unlinked.sofascore_event_id)

    def test_truly_pending_match_is_still_linked(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.pending_match.refresh_from_db()
        self.assertEqual(self.pending_match.sofascore_event_id, 778)


class ComplementSofascoreForceReprocessTest(ComplementSofascoreTestBase):
    """--force reprocesses a Match that already has sofascore_event_id set
    but is missing complement data -- directly, using the known event id,
    WITHOUT re-running fuzzy team-name matching."""

    def setUp(self):
        super().setUp()
        self.match = Match.objects.create(
            api_id=555, competition=self.competition, season=2025,
            home_team=self.home, away_team=self.away, status='FINISHED',
            utc_date=timezone.now(), sofascore_event_id=777,
            # momentum_graph/shotmap_data/best_players still null
        )
        self.mock_api.get_match_graph.return_value = {'graphPoints': [{'minute': 1, 'value': 0.1}]}

    def test_without_force_is_skipped_entirely(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025')
        self.mock_api.get_match_graph.assert_not_called()

    def test_with_force_enriches_using_existing_event_id(self):
        call_command('complement_sofascore', '--competitions', 'PL', '--seasons', '2025', '--force')
        self.mock_api.get_match_graph.assert_called_once_with(777)
        self.match.refresh_from_db()
        self.assertEqual(self.match.momentum_graph, {'graphPoints': [{'minute': 1, 'value': 0.1}]})


class SofascoreApiSeasonMatchesPaginationTest(unittest.IsolatedAsyncioTestCase):
    """SofascoreAPI.get_season_matches: paginates events/last + events/next
    instead of walking jornadas/rounds one by one.

    Regression coverage for the Champions League gap found while
    reviewing the 2026-07-25 full sync: cup-format rounds (Round of 16,
    QF, SF, Final) share the same `round` number as an earlier group-stage
    matchday, so `events/round/{n}` 404s for the ambiguous number and the
    old jornada-by-jornada fetch silently lost every knockout match (and,
    for some rounds, still 404s even with the disambiguating slug -- see
    `_paginate_season_events` docstring). Pagination doesn't depend on the
    round scheme at all, so it isn't exposed to that failure mode --
    confirmed live against SofaScore's API to recover 178/178 matches for
    a season where the old code only got 96/178."""

    def _api(self):
        return SofascoreAPI(delay_min=0, delay_max=0)

    async def test_paginates_last_until_hasNextPage_false(self):
        api = self._api()
        pages = {
            '/unique-tournament/7/season/1/events/last/0': {
                'events': [{'id': 1}, {'id': 2}], 'hasNextPage': True,
            },
            '/unique-tournament/7/season/1/events/last/1': {
                'events': [{'id': 3}], 'hasNextPage': False,
            },
        }

        async def fake_get(endpoint):
            if endpoint in pages:
                return pages[endpoint]
            raise Exception(f"Failed to fetch {endpoint}: 404")

        with mock.patch.object(SofascoreAPI, '_get', new=mock.AsyncMock(side_effect=fake_get)):
            matches = await api.get_season_matches(7, 1, status='finished')

        self.assertEqual([m['id'] for m in matches], [1, 2, 3])

    async def test_dedupes_repeated_match_id_across_pages(self):
        api = self._api()
        pages = {
            '/unique-tournament/7/season/1/events/last/0': {
                'events': [{'id': 1}, {'id': 2}], 'hasNextPage': True,
            },
            '/unique-tournament/7/season/1/events/last/1': {
                'events': [{'id': 2}, {'id': 3}], 'hasNextPage': False,
            },
        }

        async def fake_get(endpoint):
            if endpoint in pages:
                return pages[endpoint]
            raise Exception(f"Failed to fetch {endpoint}: 404")

        with mock.patch.object(SofascoreAPI, '_get', new=mock.AsyncMock(side_effect=fake_get)):
            matches = await api.get_season_matches(7, 1, status='finished')

        self.assertEqual([m['id'] for m in matches], [1, 2, 3])

    async def test_no_scheduled_matches_does_not_raise(self):
        """events/next/0 404ing (normal for a past season) must not blow up
        get_season_matches -- same tolerance the old fallback path had."""
        api = self._api()

        async def fake_get(endpoint):
            if endpoint == '/unique-tournament/7/season/1/events/last/0':
                return {'events': [{'id': 1}], 'hasNextPage': False}
            raise Exception(f"Failed to fetch {endpoint}: 404")

        with mock.patch.object(SofascoreAPI, '_get', new=mock.AsyncMock(side_effect=fake_get)):
            matches = await api.get_season_matches(7, 1, status='all')

        self.assertEqual([m['id'] for m in matches], [1])

    async def test_status_finished_never_calls_next_endpoint(self):
        api = self._api()
        calls = []

        async def fake_get(endpoint):
            calls.append(endpoint)
            return {'events': [], 'hasNextPage': False}

        with mock.patch.object(SofascoreAPI, '_get', new=mock.AsyncMock(side_effect=fake_get)):
            await api.get_season_matches(7, 1, status='finished')

        self.assertTrue(all('/events/last/' in c for c in calls))


# ---------------------------------------------------------------------------
# value-bet-insights PR1: predictions/ml/value_bets.py domain logic
# ---------------------------------------------------------------------------

class GradeForEdgeTest(TestCase):
    """Boundary tests for `grade_for_edge` -- must mirror `Bet.bet_grade`'s
    exact thresholds (A+ >10%, A >7-10%, B >5-7%, C >3-5%, D >2-3%, F <=2%,
    N/A if no edge)."""

    def test_none_edge_is_not_applicable(self):
        from predictions.ml.value_bets import grade_for_edge
        self.assertEqual(grade_for_edge(None), 'N/A')

    def test_edge_above_10_is_a_plus(self):
        from predictions.ml.value_bets import grade_for_edge
        self.assertEqual(grade_for_edge(0.101), 'A+')

    def test_edge_exactly_10_is_a_not_a_plus(self):
        from predictions.ml.value_bets import grade_for_edge
        self.assertEqual(grade_for_edge(0.10), 'A')

    def test_edge_exactly_7_is_b_not_a(self):
        from predictions.ml.value_bets import grade_for_edge
        self.assertEqual(grade_for_edge(0.07), 'B')

    def test_edge_just_above_7_is_a(self):
        from predictions.ml.value_bets import grade_for_edge
        self.assertEqual(grade_for_edge(0.071), 'A')

    def test_edge_exactly_5_is_c_not_b(self):
        from predictions.ml.value_bets import grade_for_edge
        self.assertEqual(grade_for_edge(0.05), 'C')

    def test_edge_exactly_3_is_d_not_c(self):
        from predictions.ml.value_bets import grade_for_edge
        self.assertEqual(grade_for_edge(0.03), 'D')

    def test_edge_exactly_2_is_f_not_d(self):
        from predictions.ml.value_bets import grade_for_edge
        self.assertEqual(grade_for_edge(0.02), 'F')

    def test_edge_just_above_2_is_d(self):
        from predictions.ml.value_bets import grade_for_edge
        self.assertEqual(grade_for_edge(0.021), 'D')

    def test_negative_edge_is_f(self):
        from predictions.ml.value_bets import grade_for_edge
        self.assertEqual(grade_for_edge(-0.05), 'F')


class KellyStakePctTest(TestCase):
    """Flat quarter-Kelly (fraction=0.25), capped at 5% of bankroll --
    spec's explicit resolution, NOT design's per-grade fraction table."""

    def test_uncapped_stake_uses_quarter_kelly(self):
        from predictions.ml.value_bets import kelly_stake_pct
        # b=1.0, p=0.52, q=0.48 -> full kelly = (1*0.52-0.48)/1 = 0.04
        # quarter kelly = 0.04*0.25 = 0.01 -> 1.0%
        self.assertAlmostEqual(kelly_stake_pct(0.52, 2.0), 1.0, places=6)

    def test_stake_capped_at_5_percent(self):
        from predictions.ml.value_bets import kelly_stake_pct
        # b=1.5, p=0.6, q=0.4 -> full kelly = (1.5*0.6-0.4)/1.5 = 0.3333
        # quarter kelly = 0.3333*0.25*100 = 8.33% -> capped to 5.0
        self.assertEqual(kelly_stake_pct(0.6, 2.5), 5.0)

    def test_negative_kelly_returns_zero_stake(self):
        from predictions.ml.value_bets import kelly_stake_pct
        self.assertEqual(kelly_stake_pct(0.4, 2.0), 0.0)

    def test_odds_at_or_below_1_returns_zero_stake(self):
        from predictions.ml.value_bets import kelly_stake_pct
        self.assertEqual(kelly_stake_pct(0.5, 1.0), 0.0)


class EvPerUnitTest(TestCase):
    def test_positive_edge_yields_positive_ev(self):
        from predictions.ml.value_bets import ev_per_unit
        # 0.55*(2.15-1) - 0.45 = 0.55*1.15 - 0.45 = 0.6325 - 0.45
        self.assertAlmostEqual(ev_per_unit(0.55, 2.15), 0.1825, places=6)

    def test_negative_edge_yields_negative_ev(self):
        from predictions.ml.value_bets import ev_per_unit
        # 0.4*(2.0-1) - 0.6 = 0.4 - 0.6
        self.assertAlmostEqual(ev_per_unit(0.4, 2.0), -0.2, places=6)


class ValueBetsDevigDependencyTest(TestCase):
    """Locks in the shared math `value_bets.py` builds on: de-vigged
    probabilities across all outcomes MUST sum to 1.0."""

    def test_devig_proportional_sums_to_one(self):
        from predictions.ml import odds_utils
        fair = odds_utils.devig_proportional([2.10, 3.40, 3.30])
        self.assertAlmostEqual(sum(fair), 1.0, places=6)


class BetGradeDelegatesToValueBetsTest(TestCase):
    """`Bet.bet_grade` MUST delegate to `grade_for_edge` -- one definition
    of the thresholds, not two (design decision #3). Property only, no
    migration: constructing an unsaved `Bet` is enough since `bet_grade`
    only reads `self.edge`."""

    def test_bet_grade_matches_grade_for_edge(self):
        from predictions.ml.value_bets import grade_for_edge
        bet = Bet(edge=0.084)
        self.assertEqual(bet.bet_grade, grade_for_edge(0.084))
        self.assertEqual(bet.bet_grade, 'A')

    def test_bet_grade_na_when_no_edge(self):
        bet = Bet(edge=None)
        self.assertEqual(bet.bet_grade, 'N/A')


class ValueBetsForMatchesTest(TestCase):
    """`value_bets_for_matches` -- the read-time join of Prediction + odds
    into ranked/graded/staked rows for 1X2 + Over/Under 2.5."""

    def setUp(self):
        self.competition = Competition.objects.create(
            api_id=1, name='Premier League', code='PL', country='England'
        )

    def _team(self, name):
        return Team.objects.create(name=name, short_name=name[:3].upper(), tla=name[:3].upper())

    def _match(self, home_name, away_name, days_ahead=1):
        return Match.objects.create(
            competition=self.competition,
            season=2025,
            home_team=self._team(home_name),
            away_team=self._team(away_name),
            utc_date=timezone.now() + timedelta(days=days_ahead),
            status='SCHEDULED',
        )

    def test_missing_prediction_excluded(self):
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('Home1', 'Away1')
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
        )
        # No Prediction created for this match.
        self.assertEqual(value_bets_for_matches([match]), [])

    def test_missing_odds_excluded(self):
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('Home2', 'Away2')
        Prediction.objects.create(
            match=match, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
        )
        # No MatchOddsApiFootball created for this match.
        self.assertEqual(value_bets_for_matches([match]), [])

    def test_happy_path_positive_edge_graded_and_staked(self):
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('Home3', 'Away3')
        Prediction.objects.create(
            match=match, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            # implied: 0.5, 0.33333, 0.16667 -- sums to exactly 1.0 (no vig)
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
        )
        rows = value_bets_for_matches([match])
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['market'], '1x2')
        self.assertEqual(row['selection'], 'home')
        self.assertAlmostEqual(row['edge'], 0.12, places=4)
        self.assertEqual(row['grade'], 'A+')
        self.assertEqual(row['odds'], 2.00)

    def test_single_bookmaker_flag_when_only_pinnacle_present(self):
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('Home4', 'Away4')
        Prediction.objects.create(
            match=match, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
            # b365_* left as None -- only one bookmaker covers this fixture.
        )
        rows = value_bets_for_matches([match])
        self.assertEqual(len(rows), 1)
        self.assertIn('single_bookmaker', rows[0]['risk_flags'])

    def test_prob_over_25_none_skips_ou25_market_only(self):
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('Home5', 'Away5')
        Prediction.objects.create(
            match=match, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
            prob_over_25=None,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
            pinnacle_over25=1.80, pinnacle_under25=2.20,
        )
        rows = value_bets_for_matches([match])
        markets_present = {r['market'] for r in rows}
        self.assertIn('1x2', markets_present)
        self.assertNotIn('over_under_25', markets_present)

    def test_odds_below_min_excluded_even_with_high_edge(self):
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('Home6', 'Away6')
        Prediction.objects.create(
            match=match, prob_home=0.90, prob_draw=0.05, prob_away=0.05,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            # implied: 0.7692, 0.25, 0.16667 -- huge model edge on home,
            # but price 1.30 is below the 1.50 floor -> must be excluded.
            pinnacle_home=1.30, pinnacle_draw=4.00, pinnacle_away=6.00,
        )
        rows = value_bets_for_matches([match])
        self.assertEqual(rows, [])

    def test_stale_odds_flagged_not_excluded(self):
        """Spec's explicit resolution (Scenario: 'Stale odds flagged, not
        hidden') overrides tasks/design wording of 'stale exclusion' --
        a >24h-old snapshot still appears, just carries the flag."""
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('Home7', 'Away7')
        Prediction.objects.create(
            match=match, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now() - timedelta(hours=30),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
        )
        rows = value_bets_for_matches([match])
        self.assertEqual(len(rows), 1)
        self.assertIn('stale_odds', rows[0]['risk_flags'])

    def test_results_sorted_by_edge_descending(self):
        from predictions.ml.value_bets import value_bets_for_matches
        # Lower edge (0.08) created/passed first, higher edge (0.12) second
        # -- proves sorting isn't just preserving input order.
        low_edge_match = self._match('Home8', 'Away8')
        Prediction.objects.create(
            # draw/away probs deliberately kept BELOW their fair share so
            # only the 'home' selection clears min_edge (0.03) here.
            match=low_edge_match, prob_home=0.58, prob_draw=0.30, prob_away=0.12,
        )
        MatchOddsApiFootball.objects.create(
            match=low_edge_match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
        )
        high_edge_match = self._match('Home9', 'Away9')
        Prediction.objects.create(
            match=high_edge_match, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
        )
        MatchOddsApiFootball.objects.create(
            match=high_edge_match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
        )

        rows = value_bets_for_matches([low_edge_match, high_edge_match])
        self.assertEqual(len(rows), 2)
        self.assertAlmostEqual(rows[0]['edge'], 0.12, places=4)
        self.assertAlmostEqual(rows[1]['edge'], 0.08, places=4)
        self.assertGreater(rows[0]['edge'], rows[1]['edge'])


# ============================================================================
# sdd/value-bets-corners-shots PR2: resolver 3-tuple refactor (design D8)
# and the corners market itself (D4 both-book gate, D5 bounded
# approximation + side guard, D6 per-market min-edge floor, D7 line/
# model_line row fields).
# ============================================================================


class ValueBetsResolverRefactorGoldenTest(TestCase):
    """Golden regression: existing 1x2/O-U2.5 row values must be
    NUMERICALLY unchanged after the resolver 3-tuple refactor. The only
    accepted delta is two additive null keys, 'line' and 'model_line'
    (design D7 reconciliation -- corners needs them, existing markets
    don't have a line)."""

    def setUp(self):
        self.competition = Competition.objects.create(
            api_id=99, name='Golden League', code='GL', country='Testland'
        )

    def _team(self, name):
        return Team.objects.create(name=name, short_name=name[:3].upper(), tla=name[:3].upper())

    def test_1x2_and_ou25_rows_numerically_unchanged(self):
        from predictions.ml.value_bets import value_bets_for_matches
        match = Match.objects.create(
            competition=self.competition, season=2025,
            home_team=self._team('GoldenHome'), away_team=self._team('GoldenAway'),
            utc_date=timezone.now() + timedelta(days=1), status='SCHEDULED',
        )
        Prediction.objects.create(
            match=match, prob_home=0.62, prob_draw=0.20, prob_away=0.18, prob_over_25=0.58,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
            pinnacle_over25=1.80, pinnacle_under25=2.10,
        )
        rows = value_bets_for_matches([match])
        by_market = {r['market']: r for r in rows}

        self.assertIn('1x2', by_market)
        row = by_market['1x2']
        self.assertEqual(row['selection'], 'home')
        self.assertAlmostEqual(row['edge'], 0.12, places=4)
        self.assertEqual(row['grade'], 'A+')
        self.assertEqual(row['odds'], 2.00)
        self.assertEqual(row['bookmaker'], 'pinnacle')
        self.assertIsNone(row['line'])
        self.assertIsNone(row['model_line'])

        self.assertIn('over_under_25', by_market)
        ou_row = by_market['over_under_25']
        self.assertEqual(ou_row['selection'], 'over')
        expected_fair_over = (1 / 1.8) / ((1 / 1.8) + (1 / 2.1))
        self.assertAlmostEqual(ou_row['fair_prob'], expected_fair_over, places=6)
        self.assertIsNone(ou_row['line'])
        self.assertIsNone(ou_row['model_line'])


class ValueBetsCornersMarketTest(TestCase):
    """`_market_corners` + the corners branch of `value_bets_for_matches`."""

    def setUp(self):
        self.competition = Competition.objects.create(
            api_id=100, name='Corners League', code='CL2', country='Testland'
        )

    def _team(self, name):
        return Team.objects.create(name=name, short_name=name[:3].upper(), tla=name[:3].upper())

    def _match(self, home_name, away_name, days_ahead=1):
        return Match.objects.create(
            competition=self.competition, season=2025,
            home_team=self._team(home_name), away_team=self._team(away_name),
            utc_date=timezone.now() + timedelta(days=days_ahead), status='SCHEDULED',
        )

    def test_only_one_book_priced_yields_no_corners_row(self):
        # Resolver's own defensive gate (D4), independent of the parser --
        # b365 fully priced but pinnacle_corners_* is None.
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('OneBookHome', 'OneBookAway')
        Prediction.objects.create(
            match=match, prob_home=0.40, prob_draw=0.30, prob_away=0.30,
            prob_over_95_corners=0.60,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            corners_line=9.5, b365_corners_over=1.90, b365_corners_under=1.90,
        )
        rows = value_bets_for_matches([match], min_edge=0.0)
        self.assertEqual([r for r in rows if r['market'] == 'corners'], [])

    def test_averaged_devig_matches_hand_computed_fair_prob(self):
        from predictions.ml.value_bets import value_bets_for_matches
        from predictions.ml import odds_utils
        match = self._match('AvgHome', 'AvgAway')
        Prediction.objects.create(
            match=match, prob_home=0.40, prob_draw=0.30, prob_away=0.30,
            prob_over_95_corners=0.60,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            corners_line=9.5,
            b365_corners_over=1.83, b365_corners_under=1.99,
            pinnacle_corners_over=1.87, pinnacle_corners_under=1.95,
        )
        b365_fair = odds_utils.devig_proportional([1.83, 1.99])
        pinnacle_fair = odds_utils.devig_proportional([1.87, 1.95])
        expected_fair_over = (b365_fair[0] + pinnacle_fair[0]) / 2.0

        rows = value_bets_for_matches([match], min_edge=0.0)
        corners_rows = [r for r in rows if r['market'] == 'corners']
        self.assertEqual(len(corners_rows), 1)
        self.assertAlmostEqual(corners_rows[0]['fair_prob'], expected_fair_over, places=6)
        self.assertEqual(corners_rows[0]['line'], 9.5)
        self.assertEqual(corners_rows[0]['model_line'], 9.5)

    def test_line_more_than_1_0_from_model_line_excluded(self):
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('FarHome', 'FarAway')
        Prediction.objects.create(
            match=match, prob_home=0.40, prob_draw=0.30, prob_away=0.30,
            prob_over_95_corners=0.60,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            corners_line=7.5,  # 2.0 from nearest model line (9.5) -- out of bounds
            b365_corners_over=1.90, b365_corners_under=1.90,
            pinnacle_corners_over=1.90, pinnacle_corners_under=1.90,
        )
        rows = value_bets_for_matches([match], min_edge=0.0)
        self.assertEqual([r for r in rows if r['market'] == 'corners'], [])

    def test_side_guard_line_below_model_line_emits_over_only(self):
        # 8.5 is 1.0 from model line 9.5 (in-bounds); model_line > book
        # line -> only 'over' may be emitted, even though 'under' would
        # otherwise clear the edge threshold.
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('GuardOverHome', 'GuardOverAway')
        Prediction.objects.create(
            match=match, prob_home=0.40, prob_draw=0.30, prob_away=0.30,
            # Model favours UNDER heavily -- if the guard didn't suppress
            # 'under', this would produce a corners row.
            prob_over_95_corners=0.20,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            corners_line=8.5,
            b365_corners_over=1.90, b365_corners_under=1.90,
            pinnacle_corners_over=1.90, pinnacle_corners_under=1.90,
        )
        rows = value_bets_for_matches([match], min_edge=0.0)
        self.assertEqual([r for r in rows if r['market'] == 'corners'], [])

    def test_side_guard_line_above_model_line_emits_under_only(self):
        # 11.5 is 1.0 from model line 10.5 (in-bounds); model_line < book
        # line -> only 'under' may be emitted, even though 'over' would
        # otherwise clear the edge threshold.
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('GuardUnderHome', 'GuardUnderAway')
        Prediction.objects.create(
            match=match, prob_home=0.40, prob_draw=0.30, prob_away=0.30,
            # Model favours OVER heavily -- if the guard didn't suppress
            # 'over', this would produce a corners row.
            prob_over_105_corners=0.80,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            corners_line=11.5,
            b365_corners_over=1.90, b365_corners_under=1.90,
            pinnacle_corners_over=1.90, pinnacle_corners_under=1.90,
        )
        rows = value_bets_for_matches([match], min_edge=0.0)
        self.assertEqual([r for r in rows if r['market'] == 'corners'], [])

    def test_exact_model_line_allows_under_selection(self):
        # 9.5 IS a model line -- both sides are allowed, unlike the
        # approximated cases above. Model favours UNDER here.
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('ExactHome', 'ExactAway')
        Prediction.objects.create(
            match=match, prob_home=0.40, prob_draw=0.30, prob_away=0.30,
            prob_over_95_corners=0.20,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            corners_line=9.5,
            b365_corners_over=1.90, b365_corners_under=1.90,
            pinnacle_corners_over=1.90, pinnacle_corners_under=1.90,
        )
        rows = value_bets_for_matches([match], min_edge=0.0)
        corners_rows = [r for r in rows if r['market'] == 'corners']
        self.assertEqual(len(corners_rows), 1)
        self.assertEqual(corners_rows[0]['selection'], 'under')

    def test_tie_at_equidistant_line_resolves_toward_9_5(self):
        # 10.0 is exactly 0.5 from both model lines (9.5 and 10.5) -- the
        # tie-break must resolve toward the lower line, 9.5 (design D2,
        # mirrored in the resolver's own tie-break). The real parser can
        # never produce a whole-number corners_line (D3 excludes them), so
        # this constructs the row directly via the ORM, same as the other
        # bounded-approximation tests above.
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('TieHome', 'TieAway')
        Prediction.objects.create(
            match=match, prob_home=0.40, prob_draw=0.30, prob_away=0.30,
            prob_over_95_corners=0.20,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            corners_line=10.0,
            b365_corners_over=1.90, b365_corners_under=1.90,
            pinnacle_corners_over=1.90, pinnacle_corners_under=1.90,
        )
        rows = value_bets_for_matches([match], min_edge=0.0)
        corners_rows = [r for r in rows if r['market'] == 'corners']
        self.assertEqual(len(corners_rows), 1)
        self.assertEqual(corners_rows[0]['line'], 10.0)
        self.assertEqual(corners_rows[0]['model_line'], 9.5)
        self.assertEqual(corners_rows[0]['selection'], 'under')

    def test_min_edge_floor_defaults_to_005_regardless_of_param(self):
        # Symmetric odds -> fair_over exactly 0.5. edge 0.04 clears the
        # global default (0.03) but not the corners floor (0.05).
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('FloorHome', 'FloorAway')
        Prediction.objects.create(
            match=match, prob_home=0.40, prob_draw=0.30, prob_away=0.30,
            prob_over_95_corners=0.54,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            corners_line=9.5,
            b365_corners_over=1.90, b365_corners_under=1.90,
            pinnacle_corners_over=1.90, pinnacle_corners_under=1.90,
        )
        rows = value_bets_for_matches([match])  # default min_edge=0.03
        self.assertEqual([r for r in rows if r['market'] == 'corners'], [])

    def test_edge_above_005_floor_passes_with_default_min_edge(self):
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('FloorPassHome', 'FloorPassAway')
        Prediction.objects.create(
            match=match, prob_home=0.40, prob_draw=0.30, prob_away=0.30,
            prob_over_95_corners=0.56,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            corners_line=9.5,
            b365_corners_over=1.90, b365_corners_under=1.90,
            pinnacle_corners_over=1.90, pinnacle_corners_under=1.90,
        )
        rows = value_bets_for_matches([match])  # default min_edge=0.03
        self.assertEqual(len([r for r in rows if r['market'] == 'corners']), 1)

    def test_min_edge_param_above_floor_still_wins(self):
        # Floor semantics are max(param, floor), never a ceiling override:
        # an explicit min_edge=0.10 must still exclude a 0.06 corners edge.
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('FloorParamHome', 'FloorParamAway')
        Prediction.objects.create(
            match=match, prob_home=0.40, prob_draw=0.30, prob_away=0.30,
            prob_over_95_corners=0.56,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            corners_line=9.5,
            b365_corners_over=1.90, b365_corners_under=1.90,
            pinnacle_corners_over=1.90, pinnacle_corners_under=1.90,
        )
        rows = value_bets_for_matches([match], min_edge=0.10)
        self.assertEqual([r for r in rows if r['market'] == 'corners'], [])

    def test_missing_model_prob_for_chosen_line_skips_corners_market(self):
        # corners_line resolves to model_line 9.5, but
        # prob_over_95_corners was never set on the Prediction -- corners
        # must be skipped (other markets unaffected).
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match('MissingProbHome', 'MissingProbAway')
        Prediction.objects.create(
            match=match, prob_home=0.62, prob_draw=0.20, prob_away=0.18,
        )
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=timezone.now(),
            pinnacle_home=2.00, pinnacle_draw=3.00, pinnacle_away=6.00,
            corners_line=9.5,
            b365_corners_over=1.90, b365_corners_under=1.90,
            pinnacle_corners_over=1.90, pinnacle_corners_under=1.90,
        )
        rows = value_bets_for_matches([match])
        markets_present = {r['market'] for r in rows}
        self.assertIn('1x2', markets_present)
        self.assertNotIn('corners', markets_present)

class RunFullSyncCommandTest(TestCase):
    """run_full_sync orchestrates the full data flow for an ImportJob
    (sdd/data-sync-button). Subcommands are mocked so tests never hit the
    network; the phases' argument wiring is what's under test."""

    def _make_job(self, seasons='2024,2025'):
        return ImportJob.objects.create(seasons=seasons, competitions='')

    def test_happy_path_runs_all_phases_and_completes(self):
        job = self._make_job()

        with mock.patch('predictions.management.commands.run_full_sync.call_command') as m:
            call_command('run_full_sync', job_id=job.pk)

        job.refresh_from_db()
        self.assertEqual(job.status, 'completed')
        self.assertEqual(job.progress_percentage, 100)
        self.assertIsNotNone(job.completed_at)

        calls = [call[0][0] for call in m.call_args_list]
        self.assertEqual(calls, [
            'sync_scheduled', 'sync_scheduled',
            'complement_sofascore', 'calculate_stats',
        ])
        # Each sync_scheduled gets its own season; complement/calculate get the CSV.
        seasons = [call.kwargs.get('season') for call in m.call_args_list[:2]]
        self.assertEqual(seasons, [2024, 2025])
        csv = m.call_args_list[2].kwargs.get('seasons')
        self.assertEqual(csv, '2024,2025')

    def test_phase_failure_does_not_abort_flow(self):
        job = self._make_job(seasons='2024')

        real = call_command

        def flaky_runner(*args, **kwargs):
            name = args[0] if args else kwargs.get('name')
            if name == 'complement_sofascore':
                raise RuntimeError('boom')
            return real('help', '--no-color')  # cheap no-op dispatch

        with mock.patch('predictions.management.commands.run_full_sync.call_command', side_effect=flaky_runner):
            call_command('run_full_sync', job_id=job.pk)

        job.refresh_from_db()
        self.assertEqual(job.status, 'completed')  # flow continued past the failure
        self.assertIn('[FASE FALLIDA]', job.logs)
        self.assertIn('boom', job.logs)

    def test_cancel_requested_stops_between_phases(self):
        job = self._make_job(seasons='2024')
        job.cancel_requested = True
        job.save(update_fields=['cancel_requested'])

        with mock.patch('predictions.management.commands.run_full_sync.call_command') as m:
            call_command('run_full_sync', job_id=job.pk)

        job.refresh_from_db()
        self.assertEqual(job.status, 'cancelled')
        self.assertEqual(job.progress_percentage, 0)
        m.assert_not_called()

    def test_unknown_job_raises_command_error(self):
        with self.assertRaises(ImportJob.DoesNotExist):
            call_command('run_full_sync', job_id=999999)

    def test_empty_seasons_fails_instead_of_vacuous_completion(self):
        job = self._make_job(seasons='')

        with mock.patch('predictions.management.commands.run_full_sync.call_command') as m:
            call_command('run_full_sync', job_id=job.pk)

        job.refresh_from_db()
        self.assertEqual(job.status, 'failed')
        self.assertIn('No seasons resolvable', job.error_message or '')
        m.assert_not_called()

    def test_log_capture_survives_db_lock_and_keeps_lines(self):
        # Regression (sdd/data-sync-button): a transient SQLite "database is
        # locked" used to kill the flush thread and lose the buffered lines,
        # so logs only appeared at the very end of the run. The flush must be
        # lossless: lines stay buffered and the next cycle retries.
        from django.db import OperationalError
        from predictions.management.commands.run_import_job import LogCapturingStringIO

        job = self._make_job(seasons='2024')
        stream = LogCapturingStringIO(job.pk)
        # Stop the 2s periodic flush thread before writing, so it can't race
        # the manual flushes below and consume the flaky_append call counter.
        stream.running = False
        stream.flush_thread.join(timeout=3)
        try:
            stream.write('linea uno')
            stream.write('linea dos')

            real_append = ImportJob.append_log
            calls = {'n': 0}

            def flaky_append(self, message):
                calls['n'] += 1
                if calls['n'] == 1:
                    raise OperationalError('database is locked')
                return real_append(self, message)

            with mock.patch.object(ImportJob, 'append_log', flaky_append):
                with self.assertRaises(OperationalError):
                    stream.flush_logs_to_db()
                # Lines must NOT be dropped on the transient failure.
                self.assertEqual(len(stream.log_lines), 2)
                # Second cycle succeeds and persists everything.
                stream.flush_logs_to_db()

            job.refresh_from_db()
            self.assertIn('linea uno', job.logs)
            self.assertIn('linea dos', job.logs)
        finally:
            stream.running = False
            stream.close()

    def test_omitting_job_id_creates_job_via_default_seasons(self):
        # ADR-4 (secure-sync-endpoint): with the API trigger gone, an operator
        # running this command by hand must not need a pre-existing job id.
        from predictions.management.commands.run_full_sync import _default_sync_seasons

        self.assertEqual(ImportJob.objects.count(), 0)

        with mock.patch('predictions.management.commands.run_full_sync.call_command') as m:
            call_command('run_full_sync')

        self.assertEqual(ImportJob.objects.count(), 1)
        job = ImportJob.objects.get()
        expected_seasons = ','.join(str(s) for s in _default_sync_seasons())
        self.assertEqual(job.seasons, expected_seasons)
        self.assertEqual(job.status, 'completed')
        m.assert_called()


class HealthCheckTests(TestCase):
    """`/health/` must not leak DEBUG/ALLOWED_HOSTS config (secure-sync-endpoint)."""

    def test_response_keys_are_exactly_status_and_host_header(self):
        response = self.client.get('/health/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(set(data.keys()), {'status', 'host_header'})

    def test_status_is_healthy(self):
        response = self.client.get('/health/')

        self.assertEqual(response.json()['status'], 'healthy')

    def test_host_header_echoes_request_host(self):
        response = self.client.get('/health/', HTTP_HOST='example-test-host.local')

        self.assertEqual(response.json()['host_header'], 'example-test-host.local')


class ProductionConfigGuardTests(TestCase):
    """`check_production_config` refuses to boot prod with an insecure
    SECRET_KEY or wildcard ALLOWED_HOSTS (secure-sync-endpoint)."""

    VALID_KEY = 'x' * 60

    def _check(self, **overrides):
        from onesitestats.settings import check_production_config

        kwargs = {'debug': False, 'secret_key': self.VALID_KEY, 'allowed_hosts': ['example.com']}
        kwargs.update(overrides)
        check_production_config(**kwargs)

    def test_debug_true_never_raises(self):
        self._check(debug=True, secret_key='', allowed_hosts=['*'])  # no exception

    def test_debug_false_with_insecure_default_key_raises(self):
        from django.core.exceptions import ImproperlyConfigured
        with self.assertRaises(ImproperlyConfigured):
            self._check(secret_key='django-insecure-abc123')

    def test_debug_false_with_short_key_raises(self):
        from django.core.exceptions import ImproperlyConfigured
        with self.assertRaises(ImproperlyConfigured):
            self._check(secret_key='short-key-20-chars--')

    def test_debug_false_with_empty_key_raises(self):
        from django.core.exceptions import ImproperlyConfigured
        with self.assertRaises(ImproperlyConfigured):
            self._check(secret_key='')

    def test_debug_false_with_wildcard_allowed_hosts_raises(self):
        from django.core.exceptions import ImproperlyConfigured
        with self.assertRaises(ImproperlyConfigured):
            self._check(allowed_hosts=['*'])

    def test_debug_false_with_valid_config_passes(self):
        self._check()  # no exception


# ============================================================================
# Auth: email/password signup + mandatory email verification, login, and
# Google sign-in via allauth headless (app client, /api/auth/app/). These hit
# the allauth headless JSON API directly (not DRF), so requests are posted as
# application/json and asserted against allauth's response shape:
# `{"status": <http status>, "data": {...}, "meta": {...}}`.
# ============================================================================

AUTH_BASE = '/api/auth/app/v1/auth/'


class AuthTestCase(TestCase):
    def post(self, path, payload):
        return self.client.post(
            AUTH_BASE + path,
            data=json.dumps(payload),
            content_type='application/json',
        )

    def get(self, path):
        return self.client.get(AUTH_BASE + path)


class SignupTests(AuthTestCase):
    def test_signup_creates_unverified_user_and_sends_verification_email(self):
        response = self.post('signup', {'email': 'new@example.com', 'password': 'a-strong-password-1'})
        body = response.json()

        # Mandatory verification: not fully authenticated yet, pending flow returned.
        self.assertEqual(response.status_code, 401)
        flow_ids = [f['id'] for f in body['data']['flows']]
        self.assertIn('verify_email', flow_ids)

        self.assertTrue(User.objects.filter(email='new@example.com').exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('new@example.com', mail.outbox[0].to)

    def test_signup_with_already_registered_email_does_not_leak_or_duplicate(self):
        # allauth deliberately responds the same way as a fresh signup here
        # (anti user-enumeration) instead of a distinguishable error — it
        # must not create a second User for the same email either.
        self.post('signup', {'email': 'dup@example.com', 'password': 'first-password-1'})
        response = self.post('signup', {'email': 'dup@example.com', 'password': 'second-password-1'})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(User.objects.filter(email='dup@example.com').count(), 1)


class LoginTests(AuthTestCase):
    def _signup(self, email='verify@example.com', password='a-strong-password-1'):
        self.post('signup', {'email': email, 'password': password})
        return email, password

    def _extract_verification_key(self):
        # The link embeds the key URL-encoded (e.g. ':' as '%3A'); a real
        # frontend router decodes the path param before this reaches the app,
        # so we do the same here.
        match = re.search(r'/verify-email/([^\s/]+)', mail.outbox[-1].body)
        self.assertIsNotNone(match, 'verification link not found in email body')
        return unquote(match.group(1))

    def test_login_blocked_before_email_verified(self):
        email, password = self._signup()
        response = self.post('login', {'email': email, 'password': password})
        body = response.json()

        self.assertEqual(response.status_code, 401)
        flow_ids = [f['id'] for f in body['data']['flows']]
        self.assertIn('verify_email', flow_ids)

    def test_login_after_email_verified_succeeds(self):
        email, password = self._signup()
        key = self._extract_verification_key()

        # Verifying does not log the user in by itself — it just clears the
        # `verify_email` pending flow so a subsequent login can succeed.
        verify_response = self.post('email/verify', {'key': key})
        verify_flow_ids = [f['id'] for f in verify_response.json()['data']['flows']]
        self.assertNotIn('verify_email', verify_flow_ids)

        login_response = self.post('login', {'email': email, 'password': password})
        body = login_response.json()

        self.assertEqual(login_response.status_code, 200)
        self.assertEqual(body['data']['user']['email'], email)
        self.assertIn('session_token', body['meta'])


@override_settings(SOCIALACCOUNT_PROVIDERS={
    'google': {'APPS': [{'client_id': 'test-client-id', 'secret': '', 'key': ''}]},
})
class GoogleProviderTokenTests(AuthTestCase):
    @mock.patch('allauth.socialaccount.providers.google.views._verify_and_decode')
    def test_google_token_login_creates_verified_user(self, mock_verify):
        mock_verify.return_value = {
            'sub': '1234567890',
            'email': 'googleuser@example.com',
            'email_verified': True,
            'given_name': 'Google',
            'family_name': 'User',
        }

        response = self.post('provider/token', {
            'provider': 'google',
            'process': 'login',
            'token': {'client_id': 'test-client-id', 'id_token': 'fake-id-token'},
        })
        body = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(body['data']['user']['email'], 'googleuser@example.com')
        self.assertIn('session_token', body['meta'])

        user = User.objects.get(email='googleuser@example.com')
        self.assertTrue(user.emailaddress_set.get(email='googleuser@example.com').verified)

    @mock.patch('allauth.socialaccount.providers.google.views._verify_and_decode')
    def test_google_token_wrong_client_id_rejected(self, mock_verify):
        response = self.post('provider/token', {
            'provider': 'google',
            'process': 'login',
            'token': {'client_id': 'someone-elses-client-id', 'id_token': 'fake-id-token'},
        })
        self.assertEqual(response.status_code, 400)
        mock_verify.assert_not_called()


class SessionEndpointTests(AuthTestCase):
    def test_session_unauthenticated_returns_401(self):
        response = self.get('session')
        self.assertEqual(response.status_code, 401)

    def test_session_with_valid_token_returns_user(self):
        _, password = 'signup@example.com', 'a-strong-password-1'
        user = User.objects.create_user(username='sess', email='signup@example.com', password=password)
        user.emailaddress_set.create(email='signup@example.com', verified=True, primary=True)

        login_response = self.post('login', {'email': 'signup@example.com', 'password': password})
        token = login_response.json()['meta']['session_token']

        response = self.client.get(AUTH_BASE + 'session', HTTP_X_SESSION_TOKEN=token)
        body = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(body['data']['user']['email'], 'signup@example.com')


class PublicApiUnaffectedTests(TestCase):
    """Sanity check: adding allauth's auth class must not touch the public,
    AllowAny read API (predictions.api)."""

    def test_matches_endpoint_still_public(self):
        response = self.client.get('/api/matches/')
        self.assertEqual(response.status_code, 200)
class RunTrendCalibrationCommandTest(TestCase):
    """run_trend_calibration wraps backtest_trends for an ImportJob
    (sdd/trend-calibration-web). The subcommand is mocked; params wiring,
    persist gating, cancel and error statuses are what's under test."""

    def _make_job(self, params):
        return ImportJob.objects.create(competitions='', seasons='', params=params)

    def test_happy_path_runs_backtest_and_completes(self):
        job = self._make_job({
            'start_date': '2024-01-01', 'end_date': '2024-12-31',
            'competitions': 'PL,PD', 'markets': 'over_25,btts',
            'threshold': 0.75, 'min_events': 10, 'levels': '0.75,0.80,0.85', 'min_matches': 20,
            'persist': True,
        })

        with mock.patch('predictions.management.commands.run_trend_calibration.call_command') as m:
            call_command('run_trend_calibration', job_id=job.pk)

        job.refresh_from_db()
        self.assertEqual(job.status, 'completed')
        self.assertEqual(job.progress_percentage, 100)
        self.assertIsNotNone(job.completed_at)

        name = m.call_args[0][0]
        kwargs = m.call_args.kwargs
        self.assertEqual(name, 'backtest_trends')
        self.assertEqual(kwargs['start_date'], '2024-01-01')
        self.assertEqual(kwargs['end_date'], '2024-12-31')
        self.assertEqual(kwargs['competitions'], 'PL,PD')
        self.assertEqual(kwargs['markets'], 'over_25,btts')
        self.assertEqual(kwargs['threshold'], 0.75)
        self.assertEqual(kwargs['min_events'], 10)
        self.assertEqual(kwargs['levels'], '0.75,0.80,0.85')
        self.assertEqual(kwargs['min_matches'], 20)
        self.assertTrue(kwargs['persist'])
        self.assertTrue(kwargs['confirm'])
        self.assertTrue(kwargs['json'])

    def test_stores_structured_json_result_from_real_backtest(self):
        """Real (unmocked) `call_command` run -- proves JSON round-trips into `job.result_counts`."""
        job = self._make_job({'start_date': '2024-01-01', 'end_date': '2024-01-02'})

        call_command('run_trend_calibration', job_id=job.pk)

        job.refresh_from_db()
        self.assertEqual(job.status, 'completed')
        report = json.loads(job.result_counts)
        self.assertIn('confidence_calibration', report)

    def test_report_only_when_persist_false(self):
        job = self._make_job({'start_date': '2024-01-01', 'end_date': '2024-12-31', 'persist': False})

        with mock.patch('predictions.management.commands.run_trend_calibration.call_command') as m:
            call_command('run_trend_calibration', job_id=job.pk)

        kwargs = m.call_args.kwargs
        self.assertNotIn('persist', kwargs)
        self.assertNotIn('confirm', kwargs)

    def test_cancel_before_phase_sets_cancelled(self):
        job = self._make_job({'start_date': '2024-01-01', 'end_date': '2024-12-31'})
        job.cancel_requested = True
        job.save(update_fields=['cancel_requested'])

        with mock.patch('predictions.management.commands.run_trend_calibration.call_command') as m:
            call_command('run_trend_calibration', job_id=job.pk)

        job.refresh_from_db()
        self.assertEqual(job.status, 'cancelled')
        m.assert_not_called()

    def test_missing_required_params_fails(self):
        job = self._make_job({'start_date': '2024-01-01'})

        with mock.patch('predictions.management.commands.run_trend_calibration.call_command') as m:
            call_command('run_trend_calibration', job_id=job.pk)

        job.refresh_from_db()
        self.assertEqual(job.status, 'failed')
        self.assertIn('end_date', job.error_message or '')
        m.assert_not_called()

    def test_unknown_job_raises_does_not_exist(self):
        with self.assertRaises(ImportJob.DoesNotExist):
            call_command('run_trend_calibration', job_id=999999)
class SnapshotForecastsCommandTest(TestCase):
    """`snapshot_forecasts` (change A): leakage fence, idempotency, engines,
    `--force`, `--dry-run`."""

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.home = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.away = Team.objects.create(name='Away FC', short_name='AFC', tla='AFC')
        self.opponent = Team.objects.create(name='Opponent FC', short_name='OFC', tla='OFC')
        self.now = timezone.make_aware(datetime(2026, 9, 1, 12, 0))

    def _scheduled(self, minutes_to_kickoff, **kwargs):
        return Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.home, away_team=self.away,
            utc_date=self.now + timedelta(minutes=minutes_to_kickoff),
            status='SCHEDULED', **kwargs,
        )

    @mock.patch('django.utils.timezone.now')
    def test_freeze_once_within_lookahead_window(self, mocked_now):
        mocked_now.return_value = self.now
        inside = self._scheduled(30)          # inside window (75min)
        outside = self._scheduled(90)         # outside window
        started = self._scheduled(-5)         # kickoff passed (status still SCHEDULED)

        call_command('snapshot_forecasts')

        # Only gaussian is available: no Prediction / MatchOddsApiFootball rows.
        self.assertEqual(ForecastSnapshot.objects.filter(match=inside).count(), 1)
        self.assertEqual(ForecastSnapshot.objects.filter(match=outside).count(), 0)
        self.assertEqual(ForecastSnapshot.objects.filter(match=started).count(), 0)

    @mock.patch('django.utils.timezone.now')
    def test_gaussian_and_market_engines_frozen_but_not_ensemble_without_prediction(self, mocked_now):
        mocked_now.return_value = self.now
        match = self._scheduled(30)
        MatchOddsApiFootball.objects.create(
            match=match, fetched_at=self.now,
            pinnacle_home=2.0, pinnacle_draw=3.5, pinnacle_away=3.8,
        )

        call_command('snapshot_forecasts')

        engines = set(ForecastSnapshot.objects.filter(match=match).values_list('engine', flat=True))
        self.assertEqual(engines, {'gaussian', 'market'})

    @mock.patch('django.utils.timezone.now')
    def test_ensemble_frozen_when_prediction_exists(self, mocked_now):
        mocked_now.return_value = self.now
        match = self._scheduled(30)
        Prediction.objects.create(
            match=match, prob_home=0.5, prob_draw=0.3, prob_away=0.2, model_version='v9',
        )

        call_command('snapshot_forecasts')

        snapshot = ForecastSnapshot.objects.get(match=match, engine='ensemble')
        self.assertEqual(snapshot.source_prediction.match, match)
        self.assertEqual(snapshot.engine_version, 'v9')
        rows = snapshot.probabilities.all()
        self.assertEqual(rows.count(), 3)  # only 1x2 (no extra markets in the row)

    @mock.patch('django.utils.timezone.now')
    def test_idempotent_rerun_skips_existing_snapshots(self, mocked_now):
        mocked_now.return_value = self.now
        match = self._scheduled(30)

        call_command('snapshot_forecasts')
        first_count = ForecastSnapshot.objects.filter(match=match).count()
        rows_first = ForecastProbability.objects.filter(snapshot__match=match).count()

        call_command('snapshot_forecasts')
        self.assertEqual(ForecastSnapshot.objects.filter(match=match).count(), first_count)
        self.assertEqual(ForecastProbability.objects.filter(snapshot__match=match).count(), rows_first)

    @mock.patch('django.utils.timezone.now')
    def test_dry_run_writes_nothing(self, mocked_now):
        mocked_now.return_value = self.now
        self._scheduled(30)

        call_command('snapshot_forecasts', dry_run=True)

        self.assertEqual(ForecastSnapshot.objects.count(), 0)
        self.assertEqual(ForecastProbability.objects.count(), 0)

    @mock.patch('django.utils.timezone.now')
    def test_force_recreates_only_while_future(self, mocked_now):
        mocked_now.return_value = self.now
        future = self._scheduled(30)
        # A match whose kickoff passed but that somehow has a snapshot.
        past = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.home, away_team=self.away,
            utc_date=self.now - timedelta(minutes=5), status='FINISHED',
            home_score=1, away_score=0,
        )
        stale = ForecastSnapshot.objects.create(match=past, engine='gaussian', minutes_to_kickoff=-5)

        call_command('snapshot_forecasts', force=True)

        # future match got its (re)snapshot; the past match's snapshot survives
        # untouched (never recreated once started) -- force is gated by the fence.
        self.assertTrue(ForecastSnapshot.objects.filter(match=future, engine='gaussian').exists())
        self.assertTrue(ForecastSnapshot.objects.filter(pk=stale.pk).exists())

    @mock.patch('django.utils.timezone.now')
    def test_competition_and_season_filters(self, mocked_now):
        mocked_now.return_value = self.now
        other_comp = Competition.objects.create(code='PD', name='La Liga', country='Spain')
        match_pl = self._scheduled(30)
        match_pd = Match.objects.create(
            competition=other_comp, season=2024,
            home_team=self.home, away_team=self.away,
            utc_date=self.now + timedelta(minutes=30), status='SCHEDULED',
        )

        call_command('snapshot_forecasts', competitions='PL')
        self.assertTrue(ForecastSnapshot.objects.filter(match=match_pl).exists())
        self.assertFalse(ForecastSnapshot.objects.filter(match=match_pd).exists())

        call_command('snapshot_forecasts', competitions='PD', season=2023)
        self.assertFalse(ForecastSnapshot.objects.filter(match=match_pd).exists())


class ScoreForecastsCommandTest(TestCase):
    """`score_forecasts` (change A): outcome resolution from facts, void
    rules, `--rescore`, immutability of probability."""

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.home = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.away = Team.objects.create(name='Away FC', short_name='AFC', tla='AFC')

    def _finished_match(self, days_ago, home_score, away_score, **stats):
        return Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.home, away_team=self.away,
            utc_date=timezone.now() - timedelta(days=days_ago),
            status='FINISHED', home_score=home_score, away_score=away_score, **stats,
        )

    def _snapshot(self, match, engine='gaussian'):
        return ForecastSnapshot.objects.create(
            match=match, engine=engine, minutes_to_kickoff=60,
        )

    def test_scores_1x2_from_result(self):
        match = self._finished_match(1, 2, 1)
        snapshot = self._snapshot(match)
        home_row = ForecastProbability.objects.create(
            snapshot=snapshot, market_key='1x2', line=None, selection='home', probability=0.5,
        )
        away_row = ForecastProbability.objects.create(
            snapshot=snapshot, market_key='1x2', line=None, selection='away', probability=0.3,
        )

        call_command('score_forecasts')

        home_row.refresh_from_db()
        away_row.refresh_from_db()
        self.assertEqual(home_row.outcome, 1)
        self.assertEqual(home_row.resolution_status, 'scored')
        self.assertEqual(away_row.outcome, 0)
        self.assertEqual(away_row.probability, 0.3)  # immutable

    def test_void_no_result_and_missing_stat(self):
        no_result = self._finished_match(1, None, None)
        missing_corners = self._finished_match(1, 2, 1)
        snap1 = self._snapshot(no_result)
        snap2 = self._snapshot(missing_corners, engine='market')

        row_no_result = ForecastProbability.objects.create(
            snapshot=snap1, market_key='1x2', line=None, selection='home', probability=0.5,
        )
        row_missing_corners = ForecastProbability.objects.create(
            snapshot=snap2, market_key='over_under_corners', line=9.5, selection='over', probability=0.5,
        )

        call_command('score_forecasts')

        row_no_result.refresh_from_db()
        row_missing_corners.refresh_from_db()
        self.assertEqual(row_no_result.resolution_status, 'void_no_result')
        self.assertIsNone(row_no_result.outcome)
        self.assertEqual(row_missing_corners.resolution_status, 'void_missing_stat')
        self.assertIsNone(row_missing_corners.outcome)

    def test_rescore_recomputes_scored_rows(self):
        match = self._finished_match(1, 2, 1)
        snapshot = self._snapshot(match)
        row = ForecastProbability.objects.create(
            snapshot=snapshot, market_key='1x2', line=None, selection='home', probability=0.5,
            outcome=0, resolution_status='scored', resolved_at=timezone.now(),
        )

        call_command('score_forecasts')
        row.refresh_from_db()
        self.assertEqual(row.outcome, 0)  # unchanged: not pending, no --rescore

        call_command('score_forecasts', rescore=True)
        row.refresh_from_db()
        self.assertEqual(row.outcome, 1)  # corrected from facts

    def test_older_than_backfill_window_skipped_without_rescore(self):
        old_match = self._finished_match(30, 2, 1)  # 30 days > 14-day window
        snapshot = self._snapshot(old_match)
        row = ForecastProbability.objects.create(
            snapshot=snapshot, market_key='1x2', line=None, selection='home', probability=0.5,
        )

        call_command('score_forecasts')
        row.refresh_from_db()
        self.assertEqual(row.resolution_status, 'pending')

        call_command('score_forecasts', rescore=True)
        row.refresh_from_db()
        self.assertEqual(row.resolution_status, 'scored')


class ReportForecastAccuracyCommandTest(TestCase):
    """`report_forecast_accuracy` (change A): aggregation per group,
    `--json`, `--persist` append-only, coverage."""

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.home = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.away = Team.objects.create(name='Away FC', short_name='AFC', tla='AFC')

    def _scored_pair(self, match, engine, market_key, selection, probability, outcome):
        snapshot = ForecastSnapshot.objects.create(
            match=match, engine=engine, minutes_to_kickoff=60,
        )
        ForecastProbability.objects.create(
            snapshot=snapshot, market_key=market_key, line=None,
            selection=selection, probability=probability,
            outcome=outcome, resolution_status='scored', resolved_at=timezone.now(),
        )

    def test_aggregates_brier_per_engine(self):
        m1 = Match.objects.create(
            competition=self.comp, season=2024, home_team=self.home, away_team=self.away,
            utc_date=timezone.now() - timedelta(days=1), status='FINISHED', home_score=1, away_score=0,
        )
        m2 = Match.objects.create(
            competition=self.comp, season=2024, home_team=self.away, away_team=self.home,
            utc_date=timezone.now() - timedelta(days=2), status='FINISHED', home_score=0, away_score=1,
        )
        # gaussian: perfect 1x2 -> brier 0; market: all wrong -> brier 1
        self._scored_pair(m1, 'gaussian', '1x2', 'home', 1.0, 1)
        self._scored_pair(m2, 'gaussian', '1x2', 'home', 0.0, 0)
        self._scored_pair(m1, 'market', '1x2', 'home', 1.0, 0)
        self._scored_pair(m2, 'market', '1x2', 'home', 0.0, 1)

        out = StringIO()
        with contextlib.redirect_stdout(out):
            call_command('report_forecast_accuracy', start_date='2026-01-01')

        self.assertIn('gaussian', out.getvalue())
        self.assertIn('market', out.getvalue())

    def test_json_output_and_persist_append_only(self):
        m = Match.objects.create(
            competition=self.comp, season=2024, home_team=self.home, away_team=self.away,
            utc_date=timezone.now() - timedelta(days=1), status='FINISHED', home_score=1, away_score=0,
        )
        self._scored_pair(m, 'gaussian', '1x2', 'home', 1.0, 1)

        out = StringIO()
        with contextlib.redirect_stdout(out):
            call_command('report_forecast_accuracy', json=True, start_date='2026-01-01')

        payload = json.loads(out.getvalue())
        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0]['engine'], 'gaussian')
        self.assertEqual(payload[0]['brier'], 0.0)
        self.assertEqual(payload[0]['coverage_pct'], 1.0)

        call_command('report_forecast_accuracy', persist=True, start_date='2026-01-01')
        call_command('report_forecast_accuracy', persist=True, start_date='2026-01-01')
        self.assertEqual(ForecastScoreRun.objects.count(), 2)  # append-only, never upsert

    def test_persist_requires_resolved_rows_only(self):
        m = Match.objects.create(
            competition=self.comp, season=2024, home_team=self.home, away_team=self.away,
            utc_date=timezone.now() - timedelta(days=1), status='FINISHED', home_score=1, away_score=0,
        )
        snapshot = ForecastSnapshot.objects.create(match=m, engine='gaussian', minutes_to_kickoff=60)
        ForecastProbability.objects.create(
            snapshot=snapshot, market_key='1x2', line=None, selection='home',
            probability=0.5, resolution_status='pending',
        )

        out = StringIO()
        with contextlib.redirect_stdout(out):
            call_command('report_forecast_accuracy', json=True, start_date='2026-01-01')

        payload = json.loads(out.getvalue())
        self.assertEqual(payload, [])  # pending rows excluded from the report
class SyncScheduledForecastWiringTest(TestCase):
    """sync_scheduled calls snapshot_forecasts + score_forecasts (change A)
    after _refresh_trends, forwarding the same competitions/season, isolated
    via _run_normalizer (an exception must not abort the tick)."""

    def setUp(self):
        self.competition = Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England'
        )
        ApiFootballSyncState.objects.create(
            competition=self.competition, season=2024, phase='fixtures',
        )

        self.sync_cmd_patcher = mock.patch(
            'predictions.management.commands.sync_scheduled.SyncApifootballCommand'
        )
        self.sync_cmd_patcher.start()
        self.addCleanup(self.sync_cmd_patcher.stop)

        self.api_patcher = mock.patch(
            'predictions.management.commands.sync_scheduled.APIFootball'
        )
        self.api_patcher.start()
        self.addCleanup(self.api_patcher.stop)

        self.call_command_patcher = mock.patch(
            'predictions.management.commands.sync_scheduled.call_command'
        )
        self.mock_call_command = self.call_command_patcher.start()
        self.addCleanup(self.call_command_patcher.stop)

    @override_settings(SYNC_SEASON='2024')
    def test_calls_snapshot_and_score_with_resolved_args(self):
        call_command('sync_scheduled')

        self.mock_call_command.assert_any_call(
            'snapshot_forecasts', competitions='PL', season=2024, dry_run=False,
        )
        self.mock_call_command.assert_any_call(
            'score_forecasts', competitions='PL', season=2024, dry_run=False,
        )

    @override_settings(SYNC_SEASON='2024')
    def test_exception_from_snapshot_does_not_crash_the_tick(self):
        def side_effect(name, *args, **kwargs):
            if name == 'snapshot_forecasts':
                raise RuntimeError('boom')
            return None

        self.mock_call_command.side_effect = side_effect

        call_command('sync_scheduled')  # must not raise

        self.mock_call_command.assert_any_call(
            'score_forecasts', competitions='PL', season=2024, dry_run=False,
        )
class SchedulerDailyCommandTest(TestCase):
    """`scheduler_daily` (change C): daily commands isolated, weekly adds
    calibrate/report, --dry-run invokes nothing."""

    def setUp(self):
        Competition.objects.create(
            code='PL', api_football_id=39, name='Premier League', country='England',
        )
        self.patcher = mock.patch(
            'predictions.management.commands.scheduler_daily.call_command'
        )
        self.mock_call_command = self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_daily_cadence_runs_four_commands(self):
        call_command('scheduler_daily')

        names = [c.args[0] for c in self.mock_call_command.call_args_list]
        self.assertEqual(names, [
            'predict', 'calculate_poisson_params', 'update_elo_ratings', 'calculate_team_stats',
        ])

    def test_weekly_adds_calibrate_per_competition_and_report_persist(self):
        call_command('scheduler_daily', weekly=True)

        names = [c.args[0] for c in self.mock_call_command.call_args_list]
        self.assertEqual(names.count('calibrate_market_params'), 1)
        self.assertIn(('report_forecast_accuracy',), [(c.args[0],) for c in self.mock_call_command.call_args_list])

        report_call = next(c for c in self.mock_call_command.call_args_list if c.args[0] == 'report_forecast_accuracy')
        self.assertEqual(report_call.kwargs['persist'], True)

        calibrate_call = next(c for c in self.mock_call_command.call_args_list if c.args[0] == 'calibrate_market_params')
        self.assertEqual(calibrate_call.kwargs['competition'], 'PL')

    def test_dry_run_invokes_no_command(self):
        call_command('scheduler_daily', dry_run=True)

        self.mock_call_command.assert_not_called()

    def test_exception_is_isolated_others_still_run(self):
        def side_effect(name, **kwargs):
            if name == 'predict':
                raise RuntimeError('boom')

        self.mock_call_command.side_effect = side_effect

        call_command('scheduler_daily')  # must not raise

        names = [c.args[0] for c in self.mock_call_command.call_args_list]
        self.assertIn('calculate_poisson_params', names)

    def test_no_competitions_skips(self):
        Competition.objects.all().delete()

        call_command('scheduler_daily')

        self.mock_call_command.assert_not_called()


class StalePredictionFlagTest(APITestCase):
    """`GET /api/predictions/` stale_prediction flag (change C): flags rows
    whose match already kicked off/finished; SCHEDULED rows are fresh."""

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.home = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.away = Team.objects.create(name='Away FC', short_name='AFC', tla='AFC')
        self.finished = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.home, away_team=self.away,
            utc_date=timezone.make_aware(datetime(2026, 8, 1, 15, 0)),
            status='FINISHED', home_score=2, away_score=1,
        )
        self.scheduled = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.home, away_team=self.away,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='SCHEDULED',
        )
        self.pred_finished = Prediction.objects.create(
            match=self.finished, prob_home=0.5, prob_draw=0.3, prob_away=0.2,
        )
        self.pred_scheduled = Prediction.objects.create(
            match=self.scheduled, prob_home=0.5, prob_draw=0.3, prob_away=0.2,
        )

    def test_stale_flag_true_for_finished_match_prediction(self):
        response = self.client.get('/api/predictions/')

        self.assertEqual(response.status_code, 200)
        rows = {row['match_id']: row for row in response.json()['results']}
        self.assertTrue(rows[self.finished.id]['stale_prediction'])
        self.assertFalse(rows[self.scheduled.id]['stale_prediction'])
class ValueBetsDevigEvaluationTest(TestCase):
    """market-coverage-parity D: `devig` method selector on
    `value_bets_for_matches` -- default stays proportional, 'shin' re-de-vigs
    through odds_utils.devig_shin, every row records its method, and a
    heavily-favoured book yields different fair probs (Shin's stated
    advantage)."""

    def setUp(self):
        self.competition = Competition.objects.create(
            api_id=7, name='Devig League', code='DV', country='Testland'
        )

    def _team(self, name):
        return Team.objects.create(name=name, short_name=name[:3].upper(), tla=name[:3].upper())

    def _match_with_odds(self, odds):
        match = Match.objects.create(
            competition=self.competition, season=2025,
            home_team=self._team('DevigHome'), away_team=self._team('DevigAway'),
            utc_date=timezone.now() + timedelta(days=1), status='SCHEDULED',
        )
        Prediction.objects.create(
            match=match, prob_home=0.80, prob_draw=0.12, prob_away=0.08,
        )
        MatchOddsApiFootball.objects.create(match=match, fetched_at=timezone.now(), **odds)
        return match

    def test_default_is_proportional_and_records_method(self):
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match_with_odds({
            'pinnacle_home': 1.80, 'pinnacle_draw': 3.75, 'pinnacle_away': 4.50,
        })
        rows = value_bets_for_matches([match])
        self.assertTrue(rows)
        self.assertEqual(rows[0]['devig'], 'proportional')

    def test_shin_redevigs_and_differs_from_proportional_on_favoured_book(self):
        from predictions.ml import odds_utils
        from predictions.ml.value_bets import value_bets_for_matches

        odds = {'pinnacle_home': 1.80, 'pinnacle_draw': 3.75, 'pinnacle_away': 4.50}
        match = self._match_with_odds(odds)

        prop_rows = value_bets_for_matches([match], devig='proportional')
        shin_rows = value_bets_for_matches([match], devig='shin')
        self.assertTrue(prop_rows)
        self.assertTrue(shin_rows)
        self.assertEqual(shin_rows[0]['devig'], 'shin')

        # Shin fair probs for the favourite differ from proportional on a
        # skewed book -- that is the entire point of the evaluation.
        prop_fair = prop_rows[0]['fair_prob']
        shin_fair = shin_rows[0]['fair_prob']
        manual_shin = odds_utils.devig_shin(
            [odds['pinnacle_home'], odds['pinnacle_draw'], odds['pinnacle_away']]
        )
        self.assertAlmostEqual(shin_fair, manual_shin[0], places=6)
        self.assertNotAlmostEqual(prop_fair, shin_fair, places=3)

    def test_invalid_devig_raises(self):
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match_with_odds({
            'pinnacle_home': 2.00, 'pinnacle_draw': 3.00, 'pinnacle_away': 6.00,
        })
        with self.assertRaises(ValueError):
            value_bets_for_matches([match], devig='magic')

    def test_api_serializer_exposes_devig(self):
        from predictions.api.serializers import ValueBetSerializer
        from predictions.ml.value_bets import value_bets_for_matches
        match = self._match_with_odds({
            'pinnacle_home': 2.00, 'pinnacle_draw': 3.00, 'pinnacle_away': 6.00,
        })
        rows = value_bets_for_matches([match], devig='shin')
        self.assertTrue(rows)
        data = ValueBetSerializer(rows, many=True).data
        self.assertEqual(data[0]['devig'], 'shin')

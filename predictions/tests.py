"""
Tests for apifootball-base-restructure PR1: schema changes (multi-source id
fields on Match/Team, ApiFootballSyncState checkpoint model) and the
pre-wipe backup mechanism in reset_database.py.
"""

import os
import tempfile
from datetime import timedelta
from unittest import mock

from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from predictions.api_football import APIFootball, DailyQuotaExhausted, RateBudget
from predictions.models import ApiFootballSyncState, Competition, Match, MatchOdds, Team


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

    Fix-pass discovery: `MatchOdds` (models.py) has a pre-existing, unrelated
    `OneToOneField(Match, on_delete=CASCADE)` that was never migrated (same
    drift documented in apply-progress as belonging to a future migration
    0015, NOT this PR). Because that table does not exist, ANY real
    `Match.objects.all().delete()` — including the one this test now
    genuinely exercises for CRITICAL-1 — raises `OperationalError: no such
    table: match_odds` while Django's deletion collector tries to cascade.
    This is a latent, out-of-scope production bug (reset_database would hit
    the same error against the real un-migrated dev DB today), not something
    to silently fix here by adding an unrelated migration. We create the
    `match_odds` table for the duration of this TestCase only (via
    `schema_editor`) so the wipe's success path can be tested against the
    real command without bundling the MatchOdds/Bet.closing_odds migration
    into PR1. `TransactionTestCase` (not `TestCase`) is required here because
    SQLite's schema editor cannot run schema DDL inside the outer atomic
    transaction `TestCase` wraps every test in.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with connection.schema_editor() as schema_editor:
            schema_editor.create_model(MatchOdds)

    @classmethod
    def tearDownClass(cls):
        with connection.schema_editor() as schema_editor:
            schema_editor.delete_model(MatchOdds)
        super().tearDownClass()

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

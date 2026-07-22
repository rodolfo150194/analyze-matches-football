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


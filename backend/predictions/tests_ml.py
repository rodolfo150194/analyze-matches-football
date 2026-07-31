"""
Safety-net characterization tests for `predictions/ml/*` (PR1 of the
ml-pipeline-safety-net change).

These tests prove EXISTING, UNMODIFIED behavior of the ML pipeline before any
refactor touches it in later PRs: the no-leakage invariant on every
`utc_date__lt=before_date` query, pure feature-engineering output determinism,
the chronological split in `prepare_data`, and the `save_models`/`load_models`
pickle roundtrip. No production code is changed by this file. No real model
is trained (per spec: "MUST NOT train a full real model") -- all classifier
fixtures use `DummyClassifier`.
"""

import os
import shutil
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from predictions.ml.enhanced_features import EnhancedFeatureEngineer
from predictions.ml.features import FeatureEngineer
from predictions.ml.predictor import EnhancedPredictor
from predictions.models import Competition, EloRating, Match, Team


def make_match(competition, home_team, away_team, utc_date, *, season=2024,
                status='FINISHED', home_score=1, away_score=0,
                home_score_ht=None, away_score_ht=None,
                corners_home=None, corners_away=None,
                shots_home=None, shots_away=None,
                shots_on_target_home=None, shots_on_target_away=None):
    """Fixture helper for a Match with a controllable `utc_date`."""
    return Match.objects.create(
        competition=competition,
        season=season,
        home_team=home_team,
        away_team=away_team,
        utc_date=utc_date,
        status=status,
        home_score=home_score,
        away_score=away_score,
        home_score_ht=home_score_ht,
        away_score_ht=away_score_ht,
        corners_home=corners_home,
        corners_away=corners_away,
        shots_home=shots_home,
        shots_away=shots_away,
        shots_on_target_home=shots_on_target_home,
        shots_on_target_away=shots_on_target_away,
    )


class NoLeakageTestCase(TestCase):
    """Shared fixtures: 6 historical Team A vs Team B matches, all strictly
    before CUTOFF, feeding every `before_date`-fenced feature method under
    test. Two "leak" matches (one AT cutoff, one AFTER cutoff) with extreme
    scores/stats are added per-test to prove they never change the output.
    """

    @classmethod
    def setUpTestData(cls):
        cls.competition = Competition.objects.create(
            code='TL', name='Test League', country='Testland'
        )
        cls.season = 2024
        cls.team_a = Team.objects.create(
            api_id=9001, name='Team A', short_name='A', tla='TMA'
        )
        cls.team_b = Team.objects.create(
            api_id=9002, name='Team B', short_name='B', tla='TMB'
        )

        cls.cutoff = timezone.make_aware(datetime(2024, 2, 1))
        cls.after_cutoff = timezone.make_aware(datetime(2024, 2, 2))

        # 6 historical matches, alternating venue, all with corners/shots
        # stats set (required for get_advanced_stats' corners_home__isnull
        # filter) and half-time scores set (required for get_defensive_stats).
        fixtures = [
            # (date, home, away, home_score, away_score, corners_h, corners_a,
            #  shots_h, shots_a, sot_h, sot_a, ht_h, ht_a)
            (datetime(2024, 1, 1), cls.team_a, cls.team_b, 2, 1, 6, 4, 12, 9, 5, 3, 1, 0),
            (datetime(2024, 1, 5), cls.team_b, cls.team_a, 0, 0, 3, 3, 8, 8, 2, 2, 0, 0),
            (datetime(2024, 1, 10), cls.team_a, cls.team_b, 1, 3, 5, 7, 10, 14, 3, 6, 0, 1),
            (datetime(2024, 1, 15), cls.team_b, cls.team_a, 2, 2, 4, 4, 9, 9, 4, 4, 1, 1),
            (datetime(2024, 1, 20), cls.team_a, cls.team_b, 3, 0, 8, 2, 15, 5, 7, 2, 2, 0),
            (datetime(2024, 1, 25), cls.team_b, cls.team_a, 1, 1, 5, 5, 10, 10, 3, 3, 0, 1),
        ]
        cls.historical_matches = [
            make_match(
                cls.competition, home, away, timezone.make_aware(date),
                season=cls.season, home_score=hs, away_score=as_,
                corners_home=ch, corners_away=ca, shots_home=sh, shots_away=sa,
                shots_on_target_home=sot_h, shots_on_target_away=sot_a,
                home_score_ht=ht_h, away_score_ht=ht_a,
            )
            for date, home, away, hs, as_, ch, ca, sh, sa, sot_h, sot_a, ht_h, ht_a in fixtures
        ]

    def add_leak_matches(self):
        """Two extreme-score matches that MUST NOT affect any
        `before_date=self.cutoff` computation: one AT the cutoff instant
        (proves the boundary is strict `<`, not `<=`), one AFTER it."""
        make_match(
            self.competition, self.team_a, self.team_b, self.cutoff,
            season=self.season, home_score=99, away_score=0,
            corners_home=99, corners_away=0, shots_home=99, shots_away=0,
            shots_on_target_home=99, shots_on_target_away=0,
            home_score_ht=99, away_score_ht=0,
        )
        make_match(
            self.competition, self.team_b, self.team_a, self.after_cutoff,
            season=self.season, home_score=0, away_score=99,
            corners_home=0, corners_away=99, shots_home=0, shots_away=99,
            shots_on_target_home=0, shots_on_target_away=99,
            home_score_ht=0, away_score_ht=99,
        )

    # --- Task 1.2: no-leakage for the 6 EnhancedFeatureEngineer methods ---

    def test_get_ultra_recent_form_ignores_leak_matches(self):
        fe = EnhancedFeatureEngineer()
        before = fe.get_ultra_recent_form(self.team_a.id, self.cutoff)
        self.add_leak_matches()
        after = fe.get_ultra_recent_form(self.team_a.id, self.cutoff)
        self.assertEqual(before, after)

    def test_get_momentum_ignores_leak_matches(self):
        fe = EnhancedFeatureEngineer()
        before = fe.get_momentum(self.team_a.id, self.cutoff)
        self.add_leak_matches()
        after = fe.get_momentum(self.team_a.id, self.cutoff)
        self.assertEqual(before, after)

    def test_get_advanced_stats_ignores_leak_matches(self):
        fe = EnhancedFeatureEngineer()
        before = fe.get_advanced_stats(self.team_a.id, self.cutoff)
        self.add_leak_matches()
        after = fe.get_advanced_stats(self.team_a.id, self.cutoff)
        self.assertEqual(before, after)

    def test_get_defensive_stats_ignores_leak_matches(self):
        fe = EnhancedFeatureEngineer()
        before = fe.get_defensive_stats(self.team_a.id, self.cutoff)
        self.add_leak_matches()
        after = fe.get_defensive_stats(self.team_a.id, self.cutoff)
        self.assertEqual(before, after)

    def test_get_season_home_away_split_ignores_leak_matches(self):
        fe = EnhancedFeatureEngineer()
        before = fe.get_season_home_away_split(
            self.team_a.id, self.competition.id, self.season, self.cutoff
        )
        self.add_leak_matches()
        after = fe.get_season_home_away_split(
            self.team_a.id, self.competition.id, self.season, self.cutoff
        )
        self.assertEqual(before, after)

    def test_get_h2h_advanced_ignores_leak_matches(self):
        fe = EnhancedFeatureEngineer()
        before = fe.get_h2h_advanced(self.team_a.id, self.team_b.id, self.cutoff)
        self.add_leak_matches()
        after = fe.get_h2h_advanced(self.team_a.id, self.team_b.id, self.cutoff)
        self.assertEqual(before, after)

    # --- Task 1.2 (cont'd): the base FeatureEngineer trio ---

    def test_get_team_form_ignores_leak_matches(self):
        fe = FeatureEngineer()
        before = fe.get_team_form(self.team_a.id, self.cutoff)
        self.add_leak_matches()
        after = fe.get_team_form(self.team_a.id, self.cutoff)
        self.assertEqual(before, after)

    def test_get_home_away_form_ignores_leak_matches(self):
        fe = FeatureEngineer()
        before = fe.get_home_away_form(self.team_a.id, self.cutoff, is_home=True)
        self.add_leak_matches()
        after = fe.get_home_away_form(self.team_a.id, self.cutoff, is_home=True)
        self.assertEqual(before, after)

    def test_get_head_to_head_ignores_leak_matches(self):
        fe = FeatureEngineer()
        before = fe.get_head_to_head(self.team_a.id, self.team_b.id, self.cutoff)
        self.add_leak_matches()
        after = fe.get_head_to_head(self.team_a.id, self.team_b.id, self.cutoff)
        self.assertEqual(before, after)

    # --- Task 1.3: Elo `last_match_date >= before_date` fence ---

    def test_elo_fence_uses_default_rating_when_last_match_date_not_before_cutoff(self):
        fe = EnhancedFeatureEngineer()
        # team_a: real rating, last updated safely before cutoff.
        EloRating.objects.create(
            team=self.team_a, competition=self.competition, season=None,
            rating=1600.0, last_match_date=timezone.make_aware(datetime(2024, 1, 25)),
        )
        # team_b: rating exists but was last updated AT the cutoff instant --
        # the fence (`>=`) must reject it and fall back to the 1500 default.
        EloRating.objects.create(
            team=self.team_b, competition=self.competition, season=None,
            rating=1700.0, last_match_date=self.cutoff,
        )

        features = fe.get_elo_features(
            self.team_a.id, self.team_b.id, self.competition.id, self.season, self.cutoff
        )

        self.assertEqual(features['home_elo_persistent'], 1600.0)
        self.assertEqual(features['away_elo_persistent'], 1500.0)

    # --- Task 1.4: leaky control (inline __lte) must diverge -- proves teeth ---

    def test_leaky_lte_query_diverges_from_safe_lt_query(self):
        """A deliberately buggy `__lte` filter (same shape as get_team_form's
        loop, but including the boundary) MUST see the AT-cutoff leak match
        and therefore diverge from the safe `__lt` result. If this test ever
        passes with equal results, the fixtures above have lost their power
        to catch a real leakage regression."""
        from django.db.models import Q

        def leaky_team_form(team_id, before_date):
            matches = Match.objects.filter(
                Q(home_team_id=team_id) | Q(away_team_id=team_id),
                status='FINISHED',
                utc_date__lte=before_date,  # BUG: should be __lt
            ).order_by('-utc_date')[:5]  # same n_matches=5 default as get_team_form
            goals_for = []
            for m in matches:
                is_home = m.home_team_id == team_id
                goals_for.append((m.home_score if is_home else m.away_score) or 0)
            return sum(goals_for)

        fe = FeatureEngineer()
        safe_before = fe.get_team_form(self.team_a.id, self.cutoff)['goals_for']
        leaky_before = leaky_team_form(self.team_a.id, self.cutoff)
        self.assertEqual(safe_before, leaky_before)

        self.add_leak_matches()

        safe_after = fe.get_team_form(self.team_a.id, self.cutoff)['goals_for']
        leaky_after = leaky_team_form(self.team_a.id, self.cutoff)

        # Safe method: unaffected by the AT-cutoff leak match.
        self.assertEqual(safe_before, safe_after)
        # Leaky method: DOES see the AT-cutoff match's 99 goals -- diverges.
        self.assertNotEqual(leaky_before, leaky_after)
        self.assertNotEqual(safe_after, leaky_after)

    # --- Task 1.5: feature purity / determinism ---

    def test_calculate_enhanced_features_is_pure_and_has_no_nulls(self):
        """Sparse-stats match: brand-new teams with zero history, no
        corners/shots recorded. Every ENHANCED_FEATURE_COLUMNS value must
        still be a real number (no None/NaN), and two calls must agree."""
        sparse_team_1 = Team.objects.create(api_id=9101, name='Sparse 1', short_name='S1', tla='SP1')
        sparse_team_2 = Team.objects.create(api_id=9102, name='Sparse 2', short_name='S2', tla='SP2')
        match = make_match(
            self.competition, sparse_team_1, sparse_team_2,
            timezone.make_aware(datetime(2024, 3, 1)), season=self.season,
            home_score=0, away_score=0,
        )

        fe = EnhancedFeatureEngineer()
        first = fe.calculate_enhanced_features(match)
        second = fe.calculate_enhanced_features(match)

        self.assertEqual(first, second)

        for column in EnhancedPredictor.ENHANCED_FEATURE_COLUMNS:
            value = first.get(column)
            self.assertIsNotNone(value, f'{column} is None')
            self.assertFalse(
                isinstance(value, float) and value != value,  # NaN != NaN
                f'{column} is NaN',
            )


class PrepareDataChronologicalOrderingTests(SimpleTestCase):
    """Task 1.6: `prepare_data` sorts by the silently-relied-upon
    `match_date` string key when `utc_date` is absent. Synthetic dict rows
    only -- no DB, no real ML training."""

    databases = []

    def _synthetic_row(self, match_date, result='H'):
        row = {col: 0.0 for col in EnhancedPredictor.ENHANCED_FEATURE_COLUMNS}
        row.update({
            'match_date': match_date,
            'result': result,
            'home_goals': 1,
            'away_goals': 0,
            'total_goals': 1,
            'btts': 0,
            'corners_home': 5,
            'corners_away': 4,
            'shots_home': 10,
            'shots_away': 8,
            'shots_on_target_home': 4,
            'shots_on_target_away': 3,
        })
        return row

    def test_prepare_data_sorts_shuffled_rows_chronologically(self):
        dates = ['2024-01-01', '2024-01-02', '2024-01-03', '2024-01-04', '2024-01-05']
        shuffled = [dates[2], dates[0], dates[4], dates[1], dates[3]]
        rows = [self._synthetic_row(d) for d in shuffled]

        predictor = EnhancedPredictor()
        result = predictor.prepare_data(rows)
        df = result[-1]

        self.assertEqual(df['match_date'].tolist(), sorted(dates))


class SaveLoadRoundtripTests(SimpleTestCase):
    """Task 1.7: save_models/load_models pickle roundtrip with a
    DummyClassifier -- never a real trained model."""

    databases = []

    def test_save_and_load_models_roundtrip(self):
        from sklearn.dummy import DummyClassifier

        dummy = DummyClassifier(strategy='most_frequent')
        dummy.fit([[0], [1]], [0, 1])

        predictor = EnhancedPredictor()
        predictor.models = {'result': dummy}
        predictor.stats = {'avg_total_goals': 2.5}
        predictor.training_results = {'result': {'accuracy': 0.5, 'log_loss': 0.9}}

        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, 'model.pkl')
            predictor.save_models(path)

            reloaded = EnhancedPredictor()
            reloaded.load_models(path)

        self.assertEqual(reloaded.stats, predictor.stats)
        self.assertEqual(reloaded.training_results, predictor.training_results)
        self.assertEqual(reloaded.ENHANCED_FEATURE_COLUMNS, predictor.ENHANCED_FEATURE_COLUMNS)
        self.assertEqual(
            list(reloaded.models['result'].predict([[0], [1]])),
            list(dummy.predict([[0], [1]])),
        )


class _FakePredictor:
    """Minimal stand-in for EnhancedPredictor for model_store tests: only
    needs `save_models(path)` + the attributes model_store reads."""

    def __init__(self, training_results=None, training_window=None):
        self.training_results = training_results or {}
        self.training_window = training_window

    def save_models(self, path):
        Path(path).write_bytes(b'fake-pickle-bytes')


class ModelStoreTests(SimpleTestCase):
    """Task 2.2: model_store save/list/promote/purge/pointer-resolution
    against a throwaway ML_MODELS_DIR. No DB needed."""

    databases = []

    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp())
        self._override = override_settings(ML_MODELS_DIR=self.tmpdir)
        self._override.enable()
        self.addCleanup(self._override.disable)
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)

    def test_save_version_then_list_versions_newest_first(self):
        from predictions.ml import model_store

        v1 = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2023])
        v2 = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2024])

        versions = [m['version'] for m in model_store.list_versions()]
        self.assertEqual(versions, sorted([v1, v2], reverse=True))

    def test_live_model_path_raises_model_not_promoted_with_no_pointer(self):
        from predictions.ml import model_store

        with self.assertRaises(model_store.ModelNotPromoted):
            model_store.live_model_path()

    def test_promote_then_live_model_path_resolves(self):
        from predictions.ml import model_store

        version = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2023])
        model_store.promote(version)

        self.assertEqual(model_store.promoted_version(), version)
        self.assertEqual(model_store.live_model_path().name, f'model_{version}.pkl')

    def test_purge_keeps_newest_3_and_promoted_even_if_older(self):
        from predictions.ml import model_store

        v1 = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2020])
        model_store.promote(v1)
        v2 = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2021])
        v3 = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2022])
        v4 = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2023])
        v5 = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2024])

        remaining = {m['version'] for m in model_store.list_versions()}
        # Newest 3 (v3, v4, v5) plus the promoted v1, even though v1 and v2
        # are both older than the newest-3 cutoff -- only v2 gets purged.
        self.assertEqual(remaining, {v1, v3, v4, v5})
        self.assertNotIn(v2, remaining)
        # Promoted version's artifact must still exist on disk.
        self.assertTrue(model_store.live_model_path().exists())

    def test_atomic_pointer_rewrite_leaves_no_tmp_file_and_resolves_correctly(self):
        from predictions.ml import model_store

        v1 = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2023])
        v2 = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2024])

        model_store.promote(v1)
        model_store.promote(v2)

        self.assertEqual(model_store.promoted_version(), v2)
        tmp_files = list(self.tmpdir.glob('*.tmp'))
        self.assertEqual(tmp_files, [])

    def test_version_regex_rejects_traversal(self):
        from predictions.ml.model_store import VERSION_RE

        self.assertIsNone(VERSION_RE.match('../../etc/passwd'))
        self.assertIsNone(VERSION_RE.match('/abs/path'))
        self.assertIsNone(VERSION_RE.match('20260731T101500Z/../x'))
        self.assertIsNone(VERSION_RE.match('20260731T101500Z' + os.sep + 'x'))
        self.assertIsNotNone(VERSION_RE.match('20260731T101500Z'))

    def test_pointer_with_bogus_version_raises_unknown_version(self):
        from predictions.ml import model_store

        pointer = self.tmpdir / 'current.json'
        pointer.write_text('{"version": "../../etc/passwd"}')

        with self.assertRaises(model_store.UnknownVersion):
            model_store.live_model_path()


class CallSiteTests(TestCase):
    """Phase 3 (tasks 3.1/3.3): the 4 live-model-loading commands resolve
    exclusively through model_store and fail closed (non-zero exit / raised
    error) when no promoted pointer exists -- never a silent no-op."""

    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp())
        self._override = override_settings(ML_MODELS_DIR=self.tmpdir)
        self._override.enable()
        self.addCleanup(self._override.disable)
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)

    def _make_competition_with_matches(self, code, n=120, status='FINISHED', days_future=None):
        competition = Competition.objects.create(code=code, name=f'League {code}', country='Testland')
        team_a = Team.objects.create(api_id=hash(code) % 100000 + 1, name=f'{code} A', short_name='A', tla=f'{code}A'[:3])
        team_b = Team.objects.create(api_id=hash(code) % 100000 + 2, name=f'{code} B', short_name='B', tla=f'{code}B'[:3])
        base = timezone.make_aware(datetime(2024, 1, 1))
        if days_future is not None:
            base = timezone.now() + timedelta(days=days_future)
        Match.objects.bulk_create([
            Match(
                competition=competition, season=2024, home_team=team_a, away_team=team_b,
                utc_date=base + timedelta(days=i), status=status,
                home_score=1 if status == 'FINISHED' else None,
                away_score=0 if status == 'FINISHED' else None,
            )
            for i in range(n)
        ])
        return competition

    def test_train_models_saves_version_without_promoting(self):
        from unittest import mock

        self._make_competition_with_matches('TM1', n=120)

        # train_models.py imports EnhancedPredictor lazily inside handle(), so
        # the patch target is the source module, not the command module.
        with mock.patch('predictions.ml.predictor.EnhancedPredictor') as MockPredictor:
            instance = MockPredictor.return_value
            instance.train.return_value = {}
            instance.training_results = {}
            instance.training_window = None
            instance.save_models.side_effect = lambda path: Path(path).write_bytes(b'fake')

            from io import StringIO
            out = StringIO()
            call_command('train_models', competitions='TM1', seasons='2024', stdout=out)

        output = out.getvalue()
        self.assertIn('Not promoted', output)

        from predictions.ml import model_store
        self.assertIsNone(model_store.promoted_version())
        self.assertEqual(len(model_store.list_versions()), 1)

    def test_predict_ml_method_fails_closed_with_no_promoted_model(self):
        self._make_competition_with_matches('TM2', n=1, status='SCHEDULED', days_future=1)

        with self.assertRaises(CommandError):
            call_command('predict', days=7, competitions='TM2', method='ml')

    def test_predict_ensemble_method_fails_closed_with_no_promoted_model(self):
        self._make_competition_with_matches('TM3', n=1, status='SCHEDULED', days_future=1)

        with self.assertRaises(CommandError):
            call_command('predict', days=7, competitions='TM3', method='ensemble')

    def test_ensemble_predictor_init_fails_closed_with_no_promoted_model(self):
        from predictions.ml.ensemble import EnsemblePredictor
        from predictions.ml.model_store import ModelNotPromoted

        with self.assertRaises(ModelNotPromoted):
            EnsemblePredictor()

    def test_generate_historical_predictions_fails_closed_with_no_promoted_model(self):
        with self.assertRaises(CommandError):
            call_command('generate_historical_predictions')


class PromoteModelTests(TestCase):
    """Task 4.1: promote_model --list / --version / --adopt-legacy."""

    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp())
        self._override = override_settings(ML_MODELS_DIR=self.tmpdir)
        self._override.enable()
        self.addCleanup(self._override.disable)
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)

    def test_list_shows_versions_and_is_live_flag(self):
        from io import StringIO

        from predictions.ml import model_store

        promoted = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2023])
        model_store.promote(promoted)
        other = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2024])

        out = StringIO()
        call_command('promote_model', list=True, stdout=out)
        output = out.getvalue()

        self.assertIn(promoted, output)
        self.assertIn(other, output)
        promoted_line = next(line for line in output.splitlines() if promoted in line)
        other_line = next(line for line in output.splitlines() if other in line)
        self.assertIn('live', promoted_line)
        self.assertNotIn('live', other_line)

    def test_promote_version_flag_promotes_target_version(self):
        """Neither v1 nor v2 has a recorded comparison, so each promotion
        goes through the Phase 7 gate via --force --reason -- this test
        only asserts --promote-version targets the right version, the gate
        itself is covered in depth by PromoteGateTests."""
        from predictions.ml import model_store

        v1 = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2023])
        v2 = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2024])

        call_command('promote_model', promote_version=v1, force=True, reason='bootstrap, no comparison yet')
        self.assertEqual(model_store.promoted_version(), v1)

        call_command('promote_model', promote_version=v2, force=True, reason='bootstrap, no comparison yet')
        self.assertEqual(model_store.promoted_version(), v2)

    def test_adopt_legacy_registers_as_new_version_with_null_window_and_promotes(self):
        legacy_path = self.tmpdir.parent / 'legacy_source.pkl'
        legacy_path.write_bytes(b'legacy-pickle-bytes')
        self.addCleanup(legacy_path.unlink, missing_ok=True)

        from io import StringIO

        out = StringIO()
        call_command('promote_model', adopt_legacy=str(legacy_path), stdout=out)

        from predictions.ml import model_store

        live = model_store.promoted_version()
        self.assertIsNotNone(live)
        meta = model_store.read_meta(live)
        self.assertEqual(meta['source'], 'adopt-legacy')
        self.assertIsNone(meta['window'])
        self.assertIn('Adopted', out.getvalue())

    def test_adopt_legacy_preserves_model_predictions_after_adoption(self):
        """Spec scenario: 'predict output is unchanged' after adoption --
        proven at the artifact level: the adopted model reloads through the
        new resolver with byte-identical predictions to the original."""
        from sklearn.dummy import DummyClassifier

        dummy = DummyClassifier(strategy='most_frequent')
        dummy.fit([[0], [1]], [0, 1])

        original = EnhancedPredictor()
        original.models = {'result': dummy}
        original.stats = {'avg_total_goals': 2.5}
        original.training_results = {}

        legacy_path = self.tmpdir.parent / 'legacy_source2.pkl'
        original.save_models(str(legacy_path))
        self.addCleanup(legacy_path.unlink, missing_ok=True)

        call_command('promote_model', adopt_legacy=str(legacy_path))

        from predictions.ml import model_store

        reloaded = EnhancedPredictor()
        reloaded.load_models(str(model_store.live_model_path()))

        self.assertEqual(
            list(reloaded.models['result'].predict([[0], [1]])),
            list(dummy.predict([[0], [1]])),
        )
        self.assertEqual(reloaded.stats, original.stats)


class CompareModelsTests(TestCase):
    """Phase 6 (tasks 6.1/6.2): pure `decide()` verdict table plus the
    `compare_models` command's window guard, sidecar write, and exit codes.

    Window mismatch (test 6.1's "differing window" cases) verdicts
    INCOMPARABLE rather than falling back to backtest ROI: `backtest.py`'s
    ROI simulation reads already-persisted `Prediction` rows tied to
    whichever model is currently live -- there is no data path to a
    *candidate* model's ROI without generating predictions for it first
    (a new capability, out of scope for this PR; see design's own
    "out of scope here" note on `--backtest-summary`). INCOMPARABLE is the
    "no verdict" outcome for this case.
    """

    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp())
        self._override = override_settings(ML_MODELS_DIR=self.tmpdir)
        self._override.enable()
        self.addCleanup(self._override.disable)
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)

    def _live_meta(self, **overrides):
        meta = {
            'window': {'competitions': ['PL'], 'seasons': [2023],
                       'test_start': '2023-06-01', 'test_end': '2023-08-01'},
            'metrics': {'result': {'accuracy': 0.52, 'log_loss': 0.90, 'brier': 0.60, 'rps': 0.20}},
        }
        meta.update(overrides)
        return meta

    def _save(self, metrics, window, competitions=('PL',), seasons=(2023,)):
        from predictions.ml import model_store

        return model_store.save_version(
            _FakePredictor(training_results=metrics, training_window=window),
            competitions=list(competitions), seasons=list(seasons),
        )

    # --- Task 6.1: pure decide() ---

    def test_decide_pass_when_candidate_metrics_improve(self):
        from predictions.management.commands.compare_models import decide

        candidate = self._live_meta(metrics={'result': {'accuracy': 0.55, 'log_loss': 0.85, 'brier': 0.55, 'rps': 0.18}})
        result = decide(candidate, self._live_meta())
        self.assertEqual(result['verdict'], 'PASS')

    def test_decide_pass_at_exact_2_percent_boundary(self):
        from predictions.management.commands.compare_models import decide

        # live log_loss=0.90; 0.90 * 1.02 = 0.918 is exactly 2% worse -- must
        # still PASS (the gate trips on strictly-greater-than 2%).
        candidate = self._live_meta(metrics={'result': {'accuracy': 0.52, 'log_loss': 0.918, 'brier': 0.60, 'rps': 0.20}})
        result = decide(candidate, self._live_meta())
        self.assertEqual(result['verdict'], 'PASS')

    def test_decide_fail_when_log_loss_worsens_beyond_2_percent(self):
        from predictions.management.commands.compare_models import decide

        candidate = self._live_meta(metrics={'result': {'accuracy': 0.52, 'log_loss': 0.919, 'brier': 0.60, 'rps': 0.20}})
        result = decide(candidate, self._live_meta())
        self.assertEqual(result['verdict'], 'FAIL')

    def test_decide_fail_when_brier_worsens_beyond_2_percent(self):
        from predictions.management.commands.compare_models import decide

        candidate = self._live_meta(metrics={'result': {'accuracy': 0.52, 'log_loss': 0.90, 'brier': 0.613, 'rps': 0.20}})
        result = decide(candidate, self._live_meta())
        self.assertEqual(result['verdict'], 'FAIL')

    def test_decide_fail_when_rps_worsens_beyond_2_percent(self):
        from predictions.management.commands.compare_models import decide

        candidate = self._live_meta(metrics={'result': {'accuracy': 0.52, 'log_loss': 0.90, 'brier': 0.60, 'rps': 0.205}})
        result = decide(candidate, self._live_meta())
        self.assertEqual(result['verdict'], 'FAIL')

    def test_decide_pass_when_only_advisory_market_worsens(self):
        """Design D5: the gate only looks at `result.log_loss/brier/rps`.
        Other markets (and `result.accuracy`) are advisory-only deltas."""
        from predictions.management.commands.compare_models import decide

        live = self._live_meta(metrics={
            'result': {'accuracy': 0.52, 'log_loss': 0.90, 'brier': 0.60, 'rps': 0.20},
            'over_25': {'accuracy': 0.60, 'log_loss': 0.65, 'brier': 0.22, 'rps': 0.0},
        })
        candidate = self._live_meta(metrics={
            'result': {'accuracy': 0.30, 'log_loss': 0.90, 'brier': 0.60, 'rps': 0.20},
            'over_25': {'accuracy': 0.40, 'log_loss': 1.20, 'brier': 0.50, 'rps': 0.0},
        })
        result = decide(candidate, live)
        self.assertEqual(result['verdict'], 'PASS')
        self.assertIn('over_25', result['deltas'])

    def test_decide_incomparable_when_candidate_window_is_null(self):
        from predictions.management.commands.compare_models import decide

        candidate = self._live_meta(window=None)
        result = decide(candidate, self._live_meta())
        self.assertEqual(result['verdict'], 'INCOMPARABLE')

    def test_decide_incomparable_when_live_window_is_null(self):
        from predictions.management.commands.compare_models import decide

        result = decide(self._live_meta(), self._live_meta(window=None))
        self.assertEqual(result['verdict'], 'INCOMPARABLE')

    def test_decide_incomparable_when_competitions_differ(self):
        from predictions.management.commands.compare_models import decide

        candidate = self._live_meta(window={'competitions': ['PD'], 'seasons': [2023],
                                             'test_start': '2023-06-01', 'test_end': '2023-08-01'})
        result = decide(candidate, self._live_meta())
        self.assertEqual(result['verdict'], 'INCOMPARABLE')

    def test_decide_incomparable_when_seasons_differ(self):
        from predictions.management.commands.compare_models import decide

        candidate = self._live_meta(window={'competitions': ['PL'], 'seasons': [2024],
                                             'test_start': '2023-06-01', 'test_end': '2023-08-01'})
        result = decide(candidate, self._live_meta())
        self.assertEqual(result['verdict'], 'INCOMPARABLE')

    def test_decide_incomparable_when_test_start_differs(self):
        from predictions.management.commands.compare_models import decide

        candidate = self._live_meta(window={'competitions': ['PL'], 'seasons': [2023],
                                             'test_start': '2023-07-01', 'test_end': '2023-08-01'})
        result = decide(candidate, self._live_meta())
        self.assertEqual(result['verdict'], 'INCOMPARABLE')

    def test_decide_incomparable_when_test_end_differs(self):
        from predictions.management.commands.compare_models import decide

        candidate = self._live_meta(window={'competitions': ['PL'], 'seasons': [2023],
                                             'test_start': '2023-06-01', 'test_end': '2023-09-01'})
        result = decide(candidate, self._live_meta())
        self.assertEqual(result['verdict'], 'INCOMPARABLE')

    # --- Task 6.2: the command itself ---

    def test_command_writes_comparison_into_candidate_sidecar_and_exits_0_on_pass(self):
        from predictions.ml import model_store

        window = {'competitions': ['PL'], 'seasons': [2023], 'test_start': '2023-06-01', 'test_end': '2023-08-01'}
        live = self._save({'result': {'accuracy': 0.52, 'log_loss': 0.90, 'brier': 0.60, 'rps': 0.20}}, window)
        model_store.promote(live)
        candidate = self._save({'result': {'accuracy': 0.55, 'log_loss': 0.85, 'brier': 0.55, 'rps': 0.18}}, window)

        call_command('compare_models', candidate=candidate, live=live)

        meta = model_store.read_meta(candidate)
        self.assertEqual(meta['comparison']['verdict'], 'PASS')
        self.assertEqual(meta['comparison']['against'], live)
        self.assertIn('at', meta['comparison'])
        self.assertIn('deltas', meta['comparison'])

    def test_command_exits_1_on_fail(self):
        from predictions.ml import model_store

        window = {'competitions': ['PL'], 'seasons': [2023], 'test_start': '2023-06-01', 'test_end': '2023-08-01'}
        live = self._save({'result': {'accuracy': 0.52, 'log_loss': 0.90, 'brier': 0.60, 'rps': 0.20}}, window)
        model_store.promote(live)
        candidate = self._save({'result': {'accuracy': 0.40, 'log_loss': 1.20, 'brier': 0.75, 'rps': 0.30}}, window)

        with self.assertRaises(SystemExit) as cm:
            call_command('compare_models', candidate=candidate, live=live)
        self.assertEqual(cm.exception.code, 1)
        self.assertEqual(model_store.read_meta(candidate)['comparison']['verdict'], 'FAIL')

    def test_command_exits_2_on_incomparable_window_mismatch(self):
        from predictions.ml import model_store

        live = self._save(
            {'result': {'accuracy': 0.52, 'log_loss': 0.90, 'brier': 0.60, 'rps': 0.20}},
            {'competitions': ['PL'], 'seasons': [2023], 'test_start': '2023-06-01', 'test_end': '2023-08-01'},
        )
        model_store.promote(live)
        candidate = self._save(
            {'result': {'accuracy': 0.52, 'log_loss': 0.90, 'brier': 0.60, 'rps': 0.20}},
            {'competitions': ['PL'], 'seasons': [2024], 'test_start': '2024-06-01', 'test_end': '2024-08-01'},
        )

        with self.assertRaises(SystemExit) as cm:
            call_command('compare_models', candidate=candidate, live=live)
        self.assertEqual(cm.exception.code, 2)
        self.assertEqual(model_store.read_meta(candidate)['comparison']['verdict'], 'INCOMPARABLE')

    def test_command_defaults_live_to_currently_promoted_version(self):
        from predictions.ml import model_store

        window = {'competitions': ['PL'], 'seasons': [2023], 'test_start': '2023-06-01', 'test_end': '2023-08-01'}
        live = self._save({'result': {'accuracy': 0.52, 'log_loss': 0.90, 'brier': 0.60, 'rps': 0.20}}, window)
        model_store.promote(live)
        candidate = self._save({'result': {'accuracy': 0.55, 'log_loss': 0.85, 'brier': 0.55, 'rps': 0.18}}, window)

        call_command('compare_models', candidate=candidate)

        self.assertEqual(model_store.read_meta(candidate)['comparison']['against'], live)

    def test_command_no_live_and_no_explicit_live_errors(self):
        window = {'competitions': ['PL'], 'seasons': [2023], 'test_start': '2023-06-01', 'test_end': '2023-08-01'}
        candidate = self._save({'result': {'accuracy': 0.55, 'log_loss': 0.85, 'brier': 0.55, 'rps': 0.18}}, window)

        with self.assertRaises(CommandError):
            call_command('compare_models', candidate=candidate)

    def test_command_json_output_contains_verdict(self):
        from io import StringIO
        import json

        window = {'competitions': ['PL'], 'seasons': [2023], 'test_start': '2023-06-01', 'test_end': '2023-08-01'}
        live = self._save({'result': {'accuracy': 0.52, 'log_loss': 0.90, 'brier': 0.60, 'rps': 0.20}}, window)
        from predictions.ml import model_store
        model_store.promote(live)
        candidate = self._save({'result': {'accuracy': 0.55, 'log_loss': 0.85, 'brier': 0.55, 'rps': 0.18}}, window)

        out = StringIO()
        call_command('compare_models', candidate=candidate, live=live, json=True, stdout=out)

        payload = json.loads(out.getvalue())
        self.assertEqual(payload['verdict'], 'PASS')


class PromoteGateTests(TestCase):
    """Task 7.1: promote_model hard-blocks a candidate with no recorded
    comparison, a stale comparison, or a FAIL/INCOMPARABLE verdict. The only
    override is `--force` together with `--reason "<text>"` (both mandatory,
    not either/or -- per the confirmed user decision). Rollback re-uses the
    exact same gate: `compare_models --candidate <older> --live <current>`
    then `promote_model --promote-version <older>`, no separate command."""

    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp())
        self._override = override_settings(ML_MODELS_DIR=self.tmpdir)
        self._override.enable()
        self.addCleanup(self._override.disable)
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)

    def test_refuses_when_no_comparison_recorded(self):
        from predictions.ml import model_store

        live = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2023])
        model_store.promote(live)
        candidate = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2024])

        with self.assertRaises(CommandError):
            call_command('promote_model', promote_version=candidate)

        self.assertEqual(model_store.promoted_version(), live)

    def test_refuses_when_comparison_is_stale(self):
        from predictions.ml import model_store

        old_live = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2022])
        model_store.promote(old_live)
        candidate = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2023])
        meta = model_store.read_meta(candidate)
        meta['comparison'] = {'verdict': 'PASS', 'against': old_live, 'at': 'x', 'deltas': {}}
        model_store.write_meta(candidate, meta)

        # Live moves on to a different version after the comparison was recorded.
        new_live = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2023])
        model_store.promote(new_live)

        with self.assertRaises(CommandError):
            call_command('promote_model', promote_version=candidate)

        self.assertEqual(model_store.promoted_version(), new_live)

    def test_refuses_when_verdict_is_fail(self):
        from predictions.ml import model_store

        live = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2023])
        model_store.promote(live)
        candidate = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2024])
        meta = model_store.read_meta(candidate)
        meta['comparison'] = {'verdict': 'FAIL', 'against': live, 'at': 'x', 'deltas': {}}
        model_store.write_meta(candidate, meta)

        with self.assertRaises(CommandError):
            call_command('promote_model', promote_version=candidate)

        self.assertEqual(model_store.promoted_version(), live)

    def test_refuses_when_verdict_is_incomparable(self):
        from predictions.ml import model_store

        live = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2023])
        model_store.promote(live)
        candidate = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2024])
        meta = model_store.read_meta(candidate)
        meta['comparison'] = {'verdict': 'INCOMPARABLE', 'against': live, 'at': 'x', 'deltas': {}}
        model_store.write_meta(candidate, meta)

        with self.assertRaises(CommandError):
            call_command('promote_model', promote_version=candidate)

        self.assertEqual(model_store.promoted_version(), live)

    def test_force_without_reason_errors(self):
        from predictions.ml import model_store

        live = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2023])
        model_store.promote(live)
        candidate = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2024])
        meta = model_store.read_meta(candidate)
        meta['comparison'] = {'verdict': 'FAIL', 'against': live, 'at': 'x', 'deltas': {}}
        model_store.write_meta(candidate, meta)

        with self.assertRaises(CommandError):
            call_command('promote_model', promote_version=candidate, force=True)

        self.assertEqual(model_store.promoted_version(), live)

    def test_reason_without_force_errors(self):
        from predictions.ml import model_store

        live = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2023])
        model_store.promote(live)
        candidate = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2024])

        with self.assertRaises(CommandError):
            call_command('promote_model', promote_version=candidate, reason='bootstrap manual override')

        self.assertEqual(model_store.promoted_version(), live)

    def test_forced_promotion_records_override(self):
        import json

        from predictions.ml import model_store

        live = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2023])
        model_store.promote(live)
        candidate = model_store.save_version(_FakePredictor(), competitions=['PL'], seasons=[2024])
        meta = model_store.read_meta(candidate)
        meta['comparison'] = {'verdict': 'FAIL', 'against': live, 'at': 'x', 'deltas': {}}
        model_store.write_meta(candidate, meta)

        call_command(
            'promote_model', promote_version=candidate, force=True,
            reason='known regression on a market we do not bet, manual override',
        )

        self.assertEqual(model_store.promoted_version(), candidate)
        pointer = json.loads((self.tmpdir / 'current.json').read_text())
        self.assertEqual(pointer['version'], candidate)
        self.assertEqual(pointer['override']['verdict'], 'FAIL')
        self.assertEqual(
            pointer['override']['reason'],
            'known regression on a market we do not bet, manual override',
        )
        self.assertIn('promoted_by', pointer)
        self.assertIn('promoted_at', pointer)

    def test_rollback_to_older_version_succeeds_without_force_after_fresh_comparison(self):
        """Rollback is not a separate command: re-run compare_models against
        the new live, then promote_model normally -- same gate, no --force."""
        from predictions.ml import model_store

        old_version = model_store.save_version(
            _FakePredictor(
                training_results={'result': {'accuracy': 0.55, 'log_loss': 0.85, 'brier': 0.55, 'rps': 0.18}},
                training_window={'competitions': ['PL'], 'seasons': [2023],
                                  'test_start': '2023-06-01', 'test_end': '2023-08-01'},
            ),
            competitions=['PL'], seasons=[2023],
        )
        model_store.promote(old_version)

        new_version = model_store.save_version(
            _FakePredictor(
                training_results={'result': {'accuracy': 0.40, 'log_loss': 1.20, 'brier': 0.75, 'rps': 0.30}},
                training_window={'competitions': ['PL'], 'seasons': [2023],
                                  'test_start': '2023-06-01', 'test_end': '2023-08-01'},
            ),
            competitions=['PL'], seasons=[2023],
        )
        meta = model_store.read_meta(new_version)
        meta['comparison'] = {'verdict': 'PASS', 'against': old_version, 'at': 'x', 'deltas': {}}
        model_store.write_meta(new_version, meta)
        call_command('promote_model', promote_version=new_version)
        self.assertEqual(model_store.promoted_version(), new_version)

        # new_version turns out worse in production -- roll back to old_version.
        # A fresh compare_models against the current live (new_version) gives
        # old_version a PASS verdict (it's the clearly better model).
        call_command('compare_models', candidate=old_version, live=new_version)

        call_command('promote_model', promote_version=old_version)

        self.assertEqual(model_store.promoted_version(), old_version)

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
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from predictions.ml import gaussian_markets, gaussian_params
from predictions.ml.enhanced_features import EnhancedFeatureEngineer
from predictions.ml.features import FeatureEngineer
from predictions.ml.forecast_scoring import accuracy, accuracy_argmax, brier, logloss, resolve_outcome
from predictions.ml.predictor import EnhancedPredictor
from predictions.models import (
    Competition, EloRating, ForecastProbability, ForecastSnapshot, Match,
    MarketCalibrationRun, MarketDistributionParams, MatchOddsApiFootball,
    PoissonParams, Prediction, Team, TeamMarketRate, TrendCalibrationParams,
)


def make_match(competition, home_team, away_team, utc_date, *, season=2024,
                status='FINISHED', home_score=1, away_score=0,
                home_score_ht=None, away_score_ht=None,
                corners_home=None, corners_away=None,
                shots_home=None, shots_away=None,
                shots_on_target_home=None, shots_on_target_away=None,
                yellow_cards_home=None, yellow_cards_away=None,
                red_cards_home=None, red_cards_away=None):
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
        yellow_cards_home=yellow_cards_home,
        yellow_cards_away=yellow_cards_away,
        red_cards_home=red_cards_home,
        red_cards_away=red_cards_away,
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


class MarketDistributionParamsModelTest(TestCase):
    """PR1 task 1.1 (gaussian-per-market-predictions): field shape,
    nullability, `unique_together`, and `market_key` choices for the new
    calibration model. Styled on `PoissonParams` (models.py:693) but keyed
    by latent (goal_diff/goal_total/corners_total/shots_total) rather than
    by team -- sigma is a property of the latent, not the team (design D3).
    """

    @classmethod
    def setUpTestData(cls):
        cls.competition = Competition.objects.create(
            code='GM', name='Gaussian League', country='Testland'
        )

    def test_create_with_all_fields(self):
        params = MarketDistributionParams.objects.create(
            competition=self.competition,
            season=2024,
            market_key='goal_diff',
            mu_baseline=0.3,
            sigma=1.4,
            correlation=0.15,
            sample_size=120,
        )

        self.assertEqual(params.competition, self.competition)
        self.assertEqual(params.season, 2024)
        self.assertEqual(params.market_key, 'goal_diff')
        self.assertEqual(params.mu_baseline, 0.3)
        self.assertEqual(params.sigma, 1.4)
        self.assertEqual(params.correlation, 0.15)
        self.assertEqual(params.sample_size, 120)
        self.assertIsNotNone(params.calculated_at)
        self.assertIsNotNone(params.updated_at)

    def test_season_and_correlation_are_nullable(self):
        """`season=NULL` is the competition-wide fallback tier (design's
        3-tier chain); `correlation` is only populated on the `goal_diff`
        row for BTTS (design D4) -- both must accept NULL."""
        params = MarketDistributionParams.objects.create(
            competition=self.competition,
            season=None,
            market_key='goal_total',
            mu_baseline=2.6,
            sigma=1.6,
            sample_size=80,
        )

        self.assertIsNone(params.season)
        self.assertIsNone(params.correlation)

    def test_unique_together_competition_season_market_key(self):
        from django.db import IntegrityError

        MarketDistributionParams.objects.create(
            competition=self.competition, season=2024, market_key='corners_total',
            mu_baseline=10.5, sigma=3.2, sample_size=60,
        )

        with self.assertRaises(IntegrityError):
            MarketDistributionParams.objects.create(
                competition=self.competition, season=2024, market_key='corners_total',
                mu_baseline=11.0, sigma=3.3, sample_size=70,
            )

    def test_market_key_choices_accept_all_four_latents(self):
        for key in ('goal_diff', 'goal_total', 'corners_total', 'shots_total'):
            params = MarketDistributionParams(
                competition=self.competition, season=2025, market_key=key,
                mu_baseline=1.0, sigma=1.0, sample_size=50,
            )
            params.full_clean()  # raises ValidationError if key not in choices

    def test_market_key_rejects_unknown_value(self):
        from django.core.exceptions import ValidationError

        params = MarketDistributionParams(
            competition=self.competition, season=2025, market_key='not_a_market',
            mu_baseline=1.0, sigma=1.0, sample_size=50,
        )
        with self.assertRaises(ValidationError):
            params.full_clean()


class GaussianMarketsDefaultSigmaTest(SimpleTestCase):
    """PR1 task 1.4 (gaussian-per-market-predictions): tier-3 fallback
    DEFAULT_SIGMA_* seed constants (design's Fallback Chains table, tier 3
    "default"). No DB needed -- this module has zero Django imports
    (design D1/D2)."""

    databases = []

    def test_default_sigma_goal_diff_matches_existing_handicap_precedent(self):
        """Reuses predictor.py:696-703's goal_diff_to_handicap_probs
        std_dev=1.4 precedent -- must not silently drift from it."""
        from predictions.ml.gaussian_markets import DEFAULT_SIGMA_GOAL_DIFF
        from predictions.ml.predictor import EnhancedPredictor

        import inspect
        default_std_dev = inspect.signature(
            EnhancedPredictor.goal_diff_to_handicap_probs
        ).parameters['std_dev'].default

        self.assertEqual(DEFAULT_SIGMA_GOAL_DIFF, default_std_dev)
        self.assertEqual(DEFAULT_SIGMA_GOAL_DIFF, 1.4)

    def test_default_sigma_corners_and_shots_derived_via_sqrt_of_mean(self):
        """Poisson variance-approximately-equals-mean assumption applied to
        typical match totals (enhanced_features.py:163-164's avg_corners /
        avg_shots, doubled for a rough home+away total)."""
        import math

        from predictions.ml.gaussian_markets import (
            DEFAULT_SIGMA_CORNERS,
            DEFAULT_SIGMA_SHOTS,
        )

        self.assertAlmostEqual(DEFAULT_SIGMA_CORNERS, math.sqrt(10.5), places=3)
        self.assertAlmostEqual(DEFAULT_SIGMA_SHOTS, math.sqrt(25.0), places=3)
        # sanity: corners total is smaller than shots total, so its sigma
        # must be smaller too -- proves these aren't swapped/hardcoded.
        self.assertLess(DEFAULT_SIGMA_CORNERS, DEFAULT_SIGMA_SHOTS)


class GaussianMarketsTest(SimpleTestCase):
    """PR2 (gaussian-per-market-predictions): pure latent-Gaussian
    probability functions in `ml/gaussian_markets.py` -- 1X2, handicap,
    over/under, and BTTS. No DB (design D1/D2): mirrors
    GaussianMarketsDefaultSigmaTest's SimpleTestCase pattern above."""

    databases = []

    def test_three_way_golden_example(self):
        """Spec scenario 'Golden math example': mu=0.8, sigma=1.3,
        push_threshold=0.5 (default) -> home~=0.591, draw~=0.250,
        away~=0.159 (tolerance 1e-3)."""
        from predictions.ml.gaussian_markets import three_way_probabilities

        probs = three_way_probabilities(mu=0.8, sigma=1.3)

        self.assertAlmostEqual(probs['home'], 0.591, places=3)
        self.assertAlmostEqual(probs['draw'], 0.250, places=3)
        self.assertAlmostEqual(probs['away'], 0.159, places=3)

    def test_three_way_sums_to_one_for_mu_sigma_sweep(self):
        for mu, sigma in [(0.0, 1.0), (0.8, 1.3), (-1.2, 0.9), (2.5, 2.0), (0.3, 0.5)]:
            from predictions.ml.gaussian_markets import three_way_probabilities

            probs = three_way_probabilities(mu=mu, sigma=sigma)
            self.assertAlmostEqual(
                probs['home'] + probs['draw'] + probs['away'], 1.0, places=9
            )

    def test_three_way_symmetric_when_mu_is_zero(self):
        from predictions.ml.gaussian_markets import three_way_probabilities

        probs = three_way_probabilities(mu=0.0, sigma=1.3)

        self.assertAlmostEqual(probs['home'], probs['away'], places=9)

    def test_over_probability_decreases_as_line_increases(self):
        from predictions.ml.gaussian_markets import over_probability

        lines = [1.5, 2.0, 2.5, 3.0, 3.5]
        probs = [over_probability(line, mu=2.6, sigma=1.5) for line in lines]

        for earlier, later in zip(probs, probs[1:]):
            self.assertGreater(earlier, later)

    def test_handicap_probabilities_sum_to_one_and_no_draw_key(self):
        """Spec scenario 'Non-standard line accepted': arbitrary float
        line, home+away sum to 1.0 (continuous latent -- no push mass),
        and 'draw' is not a handicap key (unlike three_way_probabilities)."""
        from predictions.ml.gaussian_markets import handicap_probabilities

        probs = handicap_probabilities(line=-1.25, mu=0.8, sigma=1.3)

        self.assertNotIn('draw', probs)
        self.assertAlmostEqual(probs['home'] + probs['away'], 1.0, places=9)

    def test_sigma_zero_or_negative_raises_valueerror_for_each_function(self):
        """Design D7: single sigma<=0 validation boundary per public
        function -- covers all 4 functions, including both sigma_total
        and sigma_diff on btts_probability."""
        from predictions.ml.gaussian_markets import (
            btts_probability,
            handicap_probabilities,
            over_probability,
            three_way_probabilities,
        )

        for bad_sigma in (0.0, -1.0):
            with self.assertRaises(ValueError):
                three_way_probabilities(mu=0.5, sigma=bad_sigma)
            with self.assertRaises(ValueError):
                over_probability(line=2.5, mu=2.5, sigma=bad_sigma)
            with self.assertRaises(ValueError):
                handicap_probabilities(line=0.0, mu=0.5, sigma=bad_sigma)
            with self.assertRaises(ValueError):
                btts_probability(
                    mu_total=2.5, mu_diff=0.3,
                    sigma_total=bad_sigma, sigma_diff=1.0, rho=0.2,
                )
            with self.assertRaises(ValueError):
                btts_probability(
                    mu_total=2.5, mu_diff=0.3,
                    sigma_total=1.5, sigma_diff=bad_sigma, rho=0.2,
                )

    def test_btts_matches_independence_factorization_when_rho_zero(self):
        """Spec scenario 'BTTS uses genuine 2D probability' -- cross-checked
        via independence: with rho=0 and mu_diff=0 (mu_home==mu_away,
        sigma_home==sigma_away), the joint orthant probability must
        factorize into over_probability(0.5, mu_home, sigma_home)**2.
        This validates correctness without coupling to implementation
        internals (no assumption about HOW the bivariate CDF is computed)."""
        import math

        from predictions.ml.gaussian_markets import btts_probability, over_probability

        mu_total, sigma_total, sigma_diff = 2.7, 1.6, 1.3
        mu_home = mu_total / 2.0
        sigma_home = math.sqrt((sigma_total ** 2 + sigma_diff ** 2) / 4.0)

        btts = btts_probability(
            mu_total=mu_total, mu_diff=0.0,
            sigma_total=sigma_total, sigma_diff=sigma_diff, rho=0.0,
        )
        expected = over_probability(0.5, mu_home, sigma_home) ** 2

        self.assertAlmostEqual(btts, expected, places=6)

    def test_btts_probability_stays_in_unit_interval_across_sweep(self):
        """Deterministic sweep (no randomness) across mu/sigma/rho
        combinations, including near-boundary rho (|rho|=0.99) to prove
        the design's clamp keeps the covariance matrix positive-definite
        without ever producing an out-of-range probability."""
        from predictions.ml.gaussian_markets import btts_probability

        cases = [
            (2.5, 0.0, 1.5, 1.4, 0.0),
            (2.5, 0.8, 1.5, 1.4, 0.5),
            (1.8, -0.5, 1.2, 1.1, -0.5),
            (3.2, 1.2, 1.8, 1.5, 0.9),
            (2.0, 0.0, 1.0, 1.0, -0.9),
            (2.5, 0.3, 1.6, 1.3, 0.99),
            (2.5, 0.3, 1.6, 1.3, -0.99),
        ]
        for mu_total, mu_diff, sigma_total, sigma_diff, rho in cases:
            prob = btts_probability(
                mu_total=mu_total, mu_diff=mu_diff,
                sigma_total=sigma_total, sigma_diff=sigma_diff, rho=rho,
            )
            self.assertGreaterEqual(prob, 0.0)
            self.assertLessEqual(prob, 1.0)


class GaussianParamsTest(TestCase):
    """PR3 (gaussian-per-market-predictions): Django-aware assembly layer
    `ml/gaussian_params.py` -- 3-tier `MarketDistributionParams` fallback
    chain, mu assembly from `PoissonParams`/`EnhancedFeatureEngineer`, BTTS
    weakest-tier reporting, and the D2 no-pickle structural guard. Needs a
    real DB (unlike `GaussianMarketsTest`'s `SimpleTestCase`) because the
    3-tier chain is a real ORM lookup."""

    @classmethod
    def setUpTestData(cls):
        cls.competition = Competition.objects.create(
            code='GP', name='Gaussian Params League', country='Testland'
        )
        cls.season = 2024
        cls.team_a = Team.objects.create(
            api_id=9101, name='Params Team A', short_name='PA', tla='PTA'
        )
        cls.team_b = Team.objects.create(
            api_id=9102, name='Params Team B', short_name='PB', tla='PTB'
        )
        cls.match = make_match(
            cls.competition, cls.team_a, cls.team_b,
            timezone.make_aware(datetime(2024, 3, 1)), season=cls.season,
        )

    def test_tier1_competition_season_row_used(self):
        from predictions.ml.gaussian_params import params_for_match

        MarketDistributionParams.objects.create(
            competition=self.competition, season=self.season, market_key='goal_diff',
            mu_baseline=0.2, sigma=1.55, sample_size=210,
        )

        result = params_for_match(self.match)

        self.assertEqual(result['goal_diff']['params_scope'], 'competition_season')
        self.assertEqual(result['goal_diff']['sigma'], 1.55)
        self.assertEqual(result['goal_diff']['sample_size'], 210)

    def test_tier2_competition_wide_row_used_when_no_season_row(self):
        from predictions.ml.gaussian_params import params_for_match

        MarketDistributionParams.objects.create(
            competition=self.competition, season=None, market_key='goal_diff',
            mu_baseline=0.1, sigma=1.62, sample_size=95,
        )

        result = params_for_match(self.match)

        self.assertEqual(result['goal_diff']['params_scope'], 'competition')
        self.assertEqual(result['goal_diff']['sigma'], 1.62)
        self.assertEqual(result['goal_diff']['sample_size'], 95)

    def test_tier3_default_constants_used_when_no_rows_exist(self):
        from predictions.ml import gaussian_markets
        from predictions.ml.gaussian_params import params_for_match

        result = params_for_match(self.match)

        for market_key, default_sigma in (
            ('goal_diff', gaussian_markets.DEFAULT_SIGMA_GOAL_DIFF),
            ('goal_total', gaussian_markets.DEFAULT_SIGMA_GOAL_TOTAL),
            ('corners_total', gaussian_markets.DEFAULT_SIGMA_CORNERS),
            ('shots_total', gaussian_markets.DEFAULT_SIGMA_SHOTS),
            ('cards_total', gaussian_markets.DEFAULT_SIGMA_CARDS),
        ):
            self.assertEqual(result[market_key]['params_scope'], 'default')
            self.assertEqual(result[market_key]['sigma'], default_sigma)
            self.assertIsNone(result[market_key]['sample_size'])

        # No PoissonParams exist either -> goal_diff/goal_total also fall
        # back to the DEFAULT_MU_* constants, mu_source='baseline'.
        self.assertEqual(result['goal_diff']['mu'], gaussian_markets.DEFAULT_MU_GOAL_DIFF)
        self.assertEqual(result['goal_total']['mu'], gaussian_markets.DEFAULT_MU_GOAL_TOTAL)
        self.assertEqual(result['goal_diff']['mu_source'], 'baseline')
        self.assertEqual(result['goal_total']['mu_source'], 'baseline')

    def test_mu_diff_and_mu_total_from_poisson_params_when_present(self):
        """mu_source='poisson' and mu matches a hand-computed
        `PoissonModel.calculate_expected_goals()` result for a fixture pair
        of `PoissonParams` rows (spec's own function, not a re-derived
        formula -- 'hand-computed' means computed via the real production
        function against known inputs, then compared to the assembly
        layer's output)."""
        from predictions.ml.gaussian_params import params_for_match
        from predictions.ml.poisson import PoissonModel

        PoissonParams.objects.create(
            team=self.team_a, competition=self.competition, season=self.season,
            attack_strength=1.2, defense_strength=0.9,
        )
        PoissonParams.objects.create(
            team=self.team_b, competition=self.competition, season=self.season,
            attack_strength=0.8, defense_strength=1.1,
        )

        lambda_home, lambda_away = PoissonModel().calculate_expected_goals(
            home_attack=1.2, home_defense=0.9, away_attack=0.8, away_defense=1.1,
        )
        expected_mu_diff = lambda_home - lambda_away
        expected_mu_total = lambda_home + lambda_away

        result = params_for_match(self.match)

        self.assertEqual(result['goal_diff']['mu_source'], 'poisson')
        self.assertEqual(result['goal_total']['mu_source'], 'poisson')
        self.assertAlmostEqual(result['goal_diff']['mu'], expected_mu_diff, places=9)
        self.assertAlmostEqual(result['goal_total']['mu'], expected_mu_total, places=9)

    def test_mu_source_is_baseline_when_poisson_params_missing_no_exception(self):
        """Never-refuse policy: missing PoissonParams for one or both teams
        must still produce SOME mu (the resolved tier's mu_baseline), never
        an exception."""
        from predictions.ml.gaussian_params import params_for_match

        # Only home team has PoissonParams -- away team's is missing.
        PoissonParams.objects.create(
            team=self.team_a, competition=self.competition, season=self.season,
            attack_strength=1.1, defense_strength=1.0,
        )
        MarketDistributionParams.objects.create(
            competition=self.competition, season=self.season, market_key='goal_diff',
            mu_baseline=0.35, sigma=1.5, sample_size=150,
        )
        MarketDistributionParams.objects.create(
            competition=self.competition, season=self.season, market_key='goal_total',
            mu_baseline=2.9, sigma=1.7, sample_size=150,
        )

        result = params_for_match(self.match)  # must not raise

        self.assertEqual(result['goal_diff']['mu_source'], 'baseline')
        self.assertEqual(result['goal_total']['mu_source'], 'baseline')
        self.assertEqual(result['goal_diff']['mu'], 0.35)
        self.assertEqual(result['goal_total']['mu'], 2.9)

    def test_btts_reports_weakest_tier_among_goal_total_goal_diff_rho(self):
        """Design D4/point 4: BTTS's overall params_scope is the WEAKEST of
        the goal_total tier, the goal_diff tier, and the rho tier."""
        from predictions.ml.gaussian_params import params_for_match

        # goal_total: strong tier (competition_season).
        MarketDistributionParams.objects.create(
            competition=self.competition, season=self.season, market_key='goal_total',
            mu_baseline=2.6, sigma=1.6, sample_size=180,
        )
        # goal_diff: weaker tier (competition-wide only), with correlation
        # set on THIS row -> rho tier matches goal_diff's own tier here.
        MarketDistributionParams.objects.create(
            competition=self.competition, season=None, market_key='goal_diff',
            mu_baseline=0.15, sigma=1.58, correlation=0.22, sample_size=140,
        )

        result = params_for_match(self.match)

        self.assertEqual(result['goal_total']['params_scope'], 'competition_season')
        self.assertEqual(result['goal_diff']['params_scope'], 'competition')
        self.assertEqual(result['goal_diff']['rho_params_scope'], 'competition')
        self.assertEqual(result['goal_diff']['rho'], 0.22)
        self.assertEqual(result['btts']['params_scope'], 'competition')

    def test_btts_rho_tier_demotes_to_default_when_correlation_is_null(self):
        """A NULL `correlation` on the resolved goal_diff row demotes ONLY
        the rho tier to 'default' -- it does not change goal_diff's own
        mu/sigma params_scope."""
        from predictions.ml import gaussian_markets
        from predictions.ml.gaussian_params import params_for_match

        MarketDistributionParams.objects.create(
            competition=self.competition, season=self.season, market_key='goal_total',
            mu_baseline=2.6, sigma=1.6, sample_size=180,
        )
        MarketDistributionParams.objects.create(
            competition=self.competition, season=self.season, market_key='goal_diff',
            mu_baseline=0.15, sigma=1.58, correlation=None, sample_size=180,
        )

        result = params_for_match(self.match)

        self.assertEqual(result['goal_diff']['params_scope'], 'competition_season')
        self.assertEqual(result['goal_diff']['rho_params_scope'], 'default')
        self.assertEqual(result['goal_diff']['rho'], gaussian_markets.DEFAULT_RHO)
        self.assertEqual(result['btts']['params_scope'], 'default')

    def test_corners_and_shots_mu_delegate_to_enhanced_feature_engineer_with_match_utc_date(self):
        """Leak-fence check (task 3.1): proves gaussian_params forwards
        `match.utc_date` as `before_date` to `get_advanced_stats` (already
        proven leak-fenced by `NoLeakageTestCase` elsewhere) rather than
        e.g. `timezone.now()` or omitting the fence."""
        from predictions.ml.enhanced_features import EnhancedFeatureEngineer
        from predictions.ml.gaussian_params import params_for_match

        make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 2, 1)),
            season=self.season, corners_home=6, corners_away=4,
            shots_home=12, shots_away=9,
        )
        # AFTER the match under test -- must never leak into its mu.
        make_match(
            self.competition, self.team_b, self.team_a,
            timezone.make_aware(datetime(2024, 3, 15)),
            season=self.season, corners_home=99, corners_away=99,
            shots_home=99, shots_away=99,
        )

        engineer = EnhancedFeatureEngineer()
        home_stats = engineer.get_advanced_stats(self.team_a.id, self.match.utc_date)
        away_stats = engineer.get_advanced_stats(self.team_b.id, self.match.utc_date)
        expected_mu_corners = home_stats['avg_corners'] + away_stats['avg_corners']
        expected_mu_shots = home_stats['avg_shots'] + away_stats['avg_shots']

        result = params_for_match(self.match)

        self.assertEqual(result['corners_total']['mu'], expected_mu_corners)
        self.assertEqual(result['shots_total']['mu'], expected_mu_shots)
        # Sanity: the leak match's 99s must not have pulled the mu up.
        self.assertLess(result['corners_total']['mu'], 20)
        self.assertLess(result['shots_total']['mu'], 40)

    def test_no_pickle_modules_imported(self):
        """D2 hard-decoupling guard. A same-process `sys.modules` check is
        unreliable here (`tests_ml.py` itself imports `EnhancedPredictor`
        at module level for other test classes), so this asserts two
        things instead: (1) `gaussian_params`'s own ACTUAL import
        statements (parsed via `ast`, not a prose substring match -- the
        module's docstring legitimately names the forbidden modules while
        explaining this very constraint) never reference the forbidden
        promoted-pickle modules, and (2) calling its public resolver
        succeeds even when nothing is promoted in an isolated
        `ML_MODELS_DIR` -- i.e. it never reaches
        `model_store.live_model_path()`, which would raise
        `ModelNotPromoted` in that state (behavioral check, per design
        D2's guard description)."""
        import ast
        import inspect

        from predictions.ml import gaussian_params
        from predictions.ml.model_store import ModelNotPromoted, live_model_path

        tree = ast.parse(inspect.getsource(gaussian_params))
        imported_modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_modules.add(node.module)

        forbidden_modules = {
            'predictions.ml.predictor', 'predictions.ml.ensemble',
            'predictions.ml.model_store', 'ml.predictor', 'ml.ensemble',
            'ml.model_store',
        }
        self.assertFalse(imported_modules & forbidden_modules)

        tmpdir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmpdir, ignore_errors=True)
        with override_settings(ML_MODELS_DIR=tmpdir):
            # Confirm nothing is promoted here, so the check below is
            # meaningful and not vacuously true.
            with self.assertRaises(ModelNotPromoted):
                live_model_path()

            result = gaussian_params.params_for_match(self.match)  # must not raise

        self.assertIn('goal_diff', result)


class CalibrateMarketParamsTest(TestCase):
    """Phase 4 (gaussian-per-market-predictions): `calibrate_market_params`
    management command. Covers the whole point of calibration -- sigma MUST
    be the RESIDUAL std dev (actual latent minus the SAME live mu
    `gaussian_params.py` computes at request time), never the raw
    league-wide std dev -- plus the `--min-sample` skip, the per-match
    leak fence, and the Brier/log-loss stdout summary."""

    @classmethod
    def setUpTestData(cls):
        cls.competition = Competition.objects.create(
            code='CM', name='Calibration League', country='Testland'
        )
        cls.season = 2024
        cls.team_a = Team.objects.create(
            api_id=9201, name='Calib Team A', short_name='CA', tla='CTA'
        )
        cls.team_b = Team.objects.create(
            api_id=9202, name='Calib Team B', short_name='CB', tla='CTB'
        )

    def test_sigma_is_residual_std_not_raw_std(self):
        """Symmetric PoissonParams -> mu_diff == 0.0 exactly (team_a's home
        advantage is exactly offset by team_b's stronger attack), so the
        actual goal-difference (an integer) equals the residual directly.
        This lets us pick a fixed, hand-picked noise list with a KNOWN
        population std dev and assert the persisted sigma recovers it --
        proving sigma is std(actual - mu), not std(actual) alone (which
        would differ here since mu happens to be 0 only by construction)."""
        import numpy as np
        from io import StringIO

        from predictions.ml.poisson import PoissonModel

        PoissonParams.objects.create(
            team=self.team_a, competition=self.competition, season=self.season,
            attack_strength=1.0, defense_strength=1.0,
        )
        PoissonParams.objects.create(
            team=self.team_b, competition=self.competition, season=self.season,
            attack_strength=1.3, defense_strength=1.0,
        )
        lambda_home, lambda_away = PoissonModel().calculate_expected_goals(
            home_attack=1.0, home_defense=1.0, away_attack=1.3, away_defense=1.0,
        )
        self.assertAlmostEqual(lambda_home - lambda_away, 0.0, places=9)  # sanity

        known_noise = [-2, -1, 0, 1, 2, -1, 1, 0]  # fixed, deterministic, non-random
        expected_sigma = float(np.std(known_noise))  # known population std dev

        base_date = timezone.make_aware(datetime(2024, 3, 1))
        for i, noise in enumerate(known_noise):
            make_match(
                self.competition, self.team_a, self.team_b,
                base_date + timedelta(days=i), season=self.season,
                home_score=2 + noise, away_score=2,
            )

        out = StringIO()
        call_command(
            'calibrate_market_params', competition='CM', season=self.season,
            min_sample=len(known_noise), stdout=out,
        )

        row = MarketDistributionParams.objects.get(
            competition=self.competition, season=self.season, market_key='goal_diff',
        )
        self.assertAlmostEqual(row.sigma, expected_sigma, places=6)
        self.assertEqual(row.sample_size, len(known_noise))

    def test_below_min_sample_writes_no_row(self):
        from io import StringIO

        PoissonParams.objects.create(
            team=self.team_a, competition=self.competition, season=self.season,
            attack_strength=1.0, defense_strength=1.0,
        )
        PoissonParams.objects.create(
            team=self.team_b, competition=self.competition, season=self.season,
            attack_strength=1.1, defense_strength=0.9,
        )
        base_date = timezone.make_aware(datetime(2024, 3, 1))
        for i in range(3):  # fewer than --min-sample below
            make_match(
                self.competition, self.team_a, self.team_b,
                base_date + timedelta(days=i), season=self.season,
                home_score=1, away_score=0,
            )

        out = StringIO()
        call_command(
            'calibrate_market_params', competition='CM', season=self.season,
            min_sample=5, stdout=out,
        )

        self.assertEqual(MarketDistributionParams.objects.count(), 0)

    def test_cards_total_row_written_from_yellow_plus_red(self):
        """market-coverage-parity D: `calibrate_market_params` now also
        calibrates `cards_total` (actual cards = yellow + red per side,
        same gate as `get_advanced_stats`: yellow must be recorded)."""
        import numpy as np
        from io import StringIO

        m1 = make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 3, 1)), season=self.season,
            home_score=1, away_score=1,
            yellow_cards_home=3, yellow_cards_away=2,
        )
        m2 = make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 3, 2)), season=self.season,
            home_score=2, away_score=0,
            yellow_cards_home=1, yellow_cards_away=1,
            red_cards_home=0, red_cards_away=1,
        )

        call_command(
            'calibrate_market_params', competition='CM', season=self.season,
            min_sample=2, stdout=StringIO(),
        )

        row = MarketDistributionParams.objects.get(
            competition=self.competition, season=self.season, market_key='cards_total',
        )
        # m1: 3+2=5, m2: 1+0+1+1=3 -> residuals vs zero-history mu (0)
        self.assertEqual(row.sample_size, 2)
        self.assertAlmostEqual(row.mu_baseline, float(np.mean([5, 3])), places=6)
        self.assertAlmostEqual(row.sigma, float(np.std([5, 3])), places=6)

    def test_leak_fence_excludes_future_match_from_earlier_matchs_mu(self):
        """Mirrors `NoLeakageTestCase`'s pattern: computes the CORRECT
        (leak-fenced) expected mu for each calibration match directly via
        `EnhancedFeatureEngineer.get_advanced_stats(team, match.utc_date)`
        -- which by construction excludes any match dated on/after
        `match.utc_date` -- then asserts the command's persisted sigma
        matches that expectation exactly. If the command instead used e.g.
        `timezone.now()` or an unfenced aggregate, `m1`'s mu would
        incorrectly absorb `leak`'s extreme corners (dated AFTER m1), and
        the persisted sigma would diverge from this expectation."""
        import numpy as np
        from io import StringIO

        m1 = make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 3, 1)), season=self.season,
            home_score=1, away_score=1, corners_home=6, corners_away=4,
        )
        leak = make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 3, 15)), season=self.season,
            home_score=2, away_score=0, corners_home=99, corners_away=99,
        )

        engineer = EnhancedFeatureEngineer()
        expected_mu_m1 = (
            engineer.get_advanced_stats(self.team_a.id, m1.utc_date)['avg_corners']
            + engineer.get_advanced_stats(self.team_b.id, m1.utc_date)['avg_corners']
        )
        expected_mu_leak = (
            engineer.get_advanced_stats(self.team_a.id, leak.utc_date)['avg_corners']
            + engineer.get_advanced_stats(self.team_b.id, leak.utc_date)['avg_corners']
        )
        self.assertEqual(expected_mu_m1, 0)  # no history before m1 -> sanity
        self.assertEqual(expected_mu_leak, 10)  # m1's 6+4 corners, dated before leak

        expected_residual_m1 = (6 + 4) - expected_mu_m1
        expected_residual_leak = (99 + 99) - expected_mu_leak
        expected_sigma = float(np.std([expected_residual_m1, expected_residual_leak]))
        expected_mu_baseline = float(np.mean([6 + 4, 99 + 99]))

        out = StringIO()
        call_command(
            'calibrate_market_params', competition='CM', season=self.season,
            min_sample=2, stdout=out,
        )

        row = MarketDistributionParams.objects.get(
            competition=self.competition, season=self.season, market_key='corners_total',
        )
        self.assertAlmostEqual(row.sigma, expected_sigma, places=6)
        self.assertAlmostEqual(row.mu_baseline, expected_mu_baseline, places=6)
        self.assertEqual(row.sample_size, 2)

    def test_prints_brier_and_logloss_summary_to_stdout(self):
        from io import StringIO

        PoissonParams.objects.create(
            team=self.team_a, competition=self.competition, season=self.season,
            attack_strength=1.1, defense_strength=0.9,
        )
        PoissonParams.objects.create(
            team=self.team_b, competition=self.competition, season=self.season,
            attack_strength=0.9, defense_strength=1.1,
        )
        base_date = timezone.make_aware(datetime(2024, 3, 1))
        scores = [(2, 1), (3, 1), (1, 1), (3, 2), (2, 1)]  # varying totals -> sigma > 0
        for i, (home_score, away_score) in enumerate(scores):
            make_match(
                self.competition, self.team_a, self.team_b,
                base_date + timedelta(days=i), season=self.season,
                home_score=home_score, away_score=away_score,
            )

        out = StringIO()
        call_command(
            'calibrate_market_params', competition='CM', season=self.season,
            min_sample=len(scores), stdout=out,
        )
        output = out.getvalue()

        self.assertIn('Brier score (Gaussian)', output)
        self.assertIn('Brier score (Poisson)', output)
        self.assertIn('Log-loss (Gaussian)', output)
        self.assertIn('Log-loss (Poisson)', output)

    def test_persists_calibration_run_matching_stdout(self):
        """E: a single run MUST write exactly one `MarketCalibrationRun` row
        whose Brier/log-loss values match what was just printed to stdout
        (parsed back out of the same summary asserted by
        `test_prints_brier_and_logloss_summary_to_stdout`)."""
        import re
        from io import StringIO

        PoissonParams.objects.create(
            team=self.team_a, competition=self.competition, season=self.season,
            attack_strength=1.1, defense_strength=0.9,
        )
        PoissonParams.objects.create(
            team=self.team_b, competition=self.competition, season=self.season,
            attack_strength=0.9, defense_strength=1.1,
        )
        base_date = timezone.make_aware(datetime(2024, 3, 1))
        scores = [(2, 1), (3, 1), (1, 1), (3, 2), (2, 1)]
        for i, (home_score, away_score) in enumerate(scores):
            make_match(
                self.competition, self.team_a, self.team_b,
                base_date + timedelta(days=i), season=self.season,
                home_score=home_score, away_score=away_score,
            )

        out = StringIO()
        call_command(
            'calibrate_market_params', competition='CM', season=self.season,
            min_sample=len(scores), stdout=out,
        )
        output = out.getvalue()

        line_match = re.search(r'at line ([\d.]+), n=(\d+)\)', output)
        expected_line = float(line_match.group(1))
        expected_n = int(line_match.group(2))
        expected_brier_gaussian = float(
            re.search(r'Brier score \(Gaussian\): ([\d.]+)', output).group(1)
        )
        expected_brier_poisson = float(
            re.search(r'Brier score \(Poisson\):\s*([\d.]+)', output).group(1)
        )
        expected_logloss_gaussian = float(
            re.search(r'Log-loss \(Gaussian\): ([\d.]+)', output).group(1)
        )
        expected_logloss_poisson = float(
            re.search(r'Log-loss \(Poisson\):\s*([\d.]+)', output).group(1)
        )

        self.assertEqual(MarketCalibrationRun.objects.count(), 1)
        row = MarketCalibrationRun.objects.get()
        self.assertEqual(row.competition, self.competition)
        self.assertEqual(row.season, self.season)
        self.assertEqual(row.market_key, 'goal_total')
        self.assertEqual(row.sample_size, expected_n)
        self.assertAlmostEqual(row.line, expected_line, places=6)
        self.assertAlmostEqual(row.brier_gaussian, expected_brier_gaussian, places=4)
        self.assertAlmostEqual(row.brier_poisson, expected_brier_poisson, places=4)
        self.assertAlmostEqual(row.logloss_gaussian, expected_logloss_gaussian, places=4)
        self.assertAlmostEqual(row.logloss_poisson, expected_logloss_poisson, places=4)

    def test_second_run_appends_without_upserting_first_row(self):
        """E: `MarketCalibrationRun` is append-only history, unlike
        `TrendCalibrationParams`/`MarketDistributionParams` (serving tables
        that upsert). Two identical runs MUST leave two rows, with the first
        row's values untouched by the second run."""
        from io import StringIO

        PoissonParams.objects.create(
            team=self.team_a, competition=self.competition, season=self.season,
            attack_strength=1.1, defense_strength=0.9,
        )
        PoissonParams.objects.create(
            team=self.team_b, competition=self.competition, season=self.season,
            attack_strength=0.9, defense_strength=1.1,
        )
        base_date = timezone.make_aware(datetime(2024, 3, 1))
        scores = [(2, 1), (3, 1), (1, 1), (3, 2), (2, 1)]
        for i, (home_score, away_score) in enumerate(scores):
            make_match(
                self.competition, self.team_a, self.team_b,
                base_date + timedelta(days=i), season=self.season,
                home_score=home_score, away_score=away_score,
            )

        call_command(
            'calibrate_market_params', competition='CM', season=self.season,
            min_sample=len(scores), stdout=StringIO(),
        )
        self.assertEqual(MarketCalibrationRun.objects.count(), 1)
        first_row = MarketCalibrationRun.objects.get()
        first_row_brier_gaussian = first_row.brier_gaussian

        call_command(
            'calibrate_market_params', competition='CM', season=self.season,
            min_sample=len(scores), stdout=StringIO(),
        )

        self.assertEqual(MarketCalibrationRun.objects.count(), 2)
        first_row.refresh_from_db()
        self.assertEqual(first_row.brier_gaussian, first_row_brier_gaussian)


class WilsonIntervalTests(SimpleTestCase):
    """Golden vectors for `predictions.ml.stats.wilson_interval` (z=1.96, hand-verified)."""

    def test_five_of_five_upper_bound_clamped_to_one(self):
        from predictions.ml.stats import wilson_interval

        lower, upper = wilson_interval(5, 5, 1.96)

        self.assertAlmostEqual(lower, 0.5655, places=4)
        self.assertEqual(upper, 1.0)

    def test_four_of_five(self):
        from predictions.ml.stats import wilson_interval

        lower, upper = wilson_interval(4, 5, 1.96)

        self.assertAlmostEqual(lower, 0.3755, places=4)
        self.assertAlmostEqual(upper, 0.9638, places=4)

    def test_eight_of_ten(self):
        from predictions.ml.stats import wilson_interval

        lower, upper = wilson_interval(8, 10, 1.96)

        self.assertAlmostEqual(lower, 0.4902, places=4)
        self.assertAlmostEqual(upper, 0.9433, places=4)

    def test_zero_of_five_lower_bound_clamped_to_zero(self):
        from predictions.ml.stats import wilson_interval

        lower, upper = wilson_interval(0, 5, 1.96)

        self.assertEqual(lower, 0.0)
        self.assertAlmostEqual(upper, 0.4345, places=4)

    def test_zero_sample_returns_none_bounds(self):
        from predictions.ml.stats import wilson_interval

        self.assertEqual(wilson_interval(0, 0, 1.96), (None, None))


class ZForConfidenceTests(SimpleTestCase):
    """Golden vectors for `predictions.ml.stats.z_for_confidence` (two-sided normal quantile)."""

    def test_70_percent(self):
        from predictions.ml.stats import z_for_confidence

        self.assertAlmostEqual(z_for_confidence(0.70), 1.0364, places=4)

    def test_80_percent(self):
        from predictions.ml.stats import z_for_confidence

        self.assertAlmostEqual(z_for_confidence(0.80), 1.2816, places=4)

    def test_90_percent(self):
        from predictions.ml.stats import z_for_confidence

        self.assertAlmostEqual(z_for_confidence(0.90), 1.6449, places=4)

    def test_95_percent(self):
        from predictions.ml.stats import z_for_confidence

        self.assertAlmostEqual(z_for_confidence(0.95), 1.9600, places=4)


class AggregateLiftTests(SimpleTestCase):
    """Task 3.1: `predictions.ml.trend_backtest.aggregate_lift` -- pure, no
    DB. Hand-built `collect_trend_observations`-shaped dicts -> known
    lift/precision/baseline, plus the zero-baseline edge case."""

    def test_lift_precision_baseline_from_hand_built_observations(self):
        from predictions.ml.trend_backtest import aggregate_lift

        observations = [
            {'competition_id': 1, 'market': 'over_25', 'fired': True, 'hit': True},
            {'competition_id': 1, 'market': 'over_25', 'fired': True, 'hit': True},
            {'competition_id': 1, 'market': 'over_25', 'fired': True, 'hit': False},
            {'competition_id': 1, 'market': 'over_25', 'fired': False, 'hit': True},
            {'competition_id': 1, 'market': 'over_25', 'fired': False, 'hit': False},
        ]

        report = aggregate_lift(observations)

        entry = report['over_25']
        self.assertEqual(entry['events'], 5)
        self.assertEqual(entry['fired_events'], 3)
        self.assertAlmostEqual(entry['baseline'], 3 / 5)
        self.assertAlmostEqual(entry['precision'], 2 / 3)
        self.assertAlmostEqual(entry['lift'], 2 / 3 - 3 / 5)

    def test_zero_baseline_when_no_observation_ever_hits(self):
        from predictions.ml.trend_backtest import aggregate_lift

        observations = [
            {'competition_id': 1, 'market': 'cards', 'fired': True, 'hit': False},
            {'competition_id': 1, 'market': 'cards', 'fired': False, 'hit': False},
        ]

        report = aggregate_lift(observations)

        entry = report['cards']
        self.assertEqual(entry['baseline'], 0.0)
        self.assertEqual(entry['precision'], 0.0)
        self.assertEqual(entry['lift'], 0.0)

    def test_no_fired_observations_reports_none_precision_and_lift(self):
        from predictions.ml.trend_backtest import aggregate_lift

        observations = [
            {'competition_id': 1, 'market': 'btts', 'fired': False, 'hit': True},
            {'competition_id': 1, 'market': 'btts', 'fired': False, 'hit': False},
        ]

        report = aggregate_lift(observations)

        entry = report['btts']
        self.assertEqual(entry['baseline'], 0.5)
        self.assertIsNone(entry['precision'])
        self.assertIsNone(entry['lift'])

    def test_by_competition_groups_separately_per_competition(self):
        from predictions.ml.trend_backtest import aggregate_lift

        observations = [
            {'competition_id': 1, 'market': 'over_25', 'fired': True, 'hit': True},
            {'competition_id': 2, 'market': 'over_25', 'fired': True, 'hit': False},
        ]

        report = aggregate_lift(observations, by_competition=True)

        self.assertEqual(report['over_25'][1]['precision'], 1.0)
        self.assertEqual(report['over_25'][2]['precision'], 0.0)


class ScoreConfidenceLevelTests(SimpleTestCase):
    """Phase 2: `predictions.ml.trend_backtest.score_confidence_level` --
    the standalone per-candidate-level scorer extracted from
    `sweep_confidence_levels`' inner loop (design D-8 interface #1). Reuses
    the same fixture shape as `SweepConfidenceLevelsTests` so both suites
    stay golden-vector consistent.
    """

    @staticmethod
    def _pair(match_id, market, home_hits, away_hits, home_forward, away_forward, n=10):
        return [
            {'match_id': match_id, 'market': market, 'side': 'home',
             'hits': home_hits, 'n': n, 'forward_rate': home_forward},
            {'match_id': match_id, 'market': market, 'side': 'away',
             'hits': away_hits, 'n': n, 'forward_rate': away_forward},
        ]

    def test_returns_dict_for_qualifying_level(self):
        """3 "strong" pairs (9/10 vs 1/10) all fire and hit at 0.80 (same
        fixture as `SweepConfidenceLevelsTests.test_argmax_...`'s strong
        group) -> the exact 7-key result dict `sweep_confidence_levels`
        computes internally for that level."""
        from predictions.ml.stats import z_for_confidence
        from predictions.ml.trend_backtest import score_confidence_level

        observations = []
        for i in range(3):
            observations += self._pair(i, 'over_25', 9, 1, 0.9, 0.1)

        result = score_confidence_level(observations, 0.80, min_events=3)

        self.assertEqual(result, {
            'confidence_level': 0.80, 'z': z_for_confidence(0.80),
            'precision': 1.0, 'baseline_precision': 0.0, 'lift': 1.0,
            'events': 3, 'matches_evaluated': 3,
        })

    def test_returns_none_below_min_events(self):
        from predictions.ml.trend_backtest import score_confidence_level

        observations = self._pair(1, 'over_25', 9, 1, 0.9, 0.1)

        result = score_confidence_level(observations, 0.80, min_events=5)

        self.assertIsNone(result)

    def test_returns_none_with_zero_decidable_fires_regardless_of_min_events(self):
        """Overlapping CIs at every pair -> zero decidable fires. With
        `min_events<=0` the `decidable_fires < min_events` gate alone never
        trips (0 < 0 is False), so `precision = hits / decidable_fires`
        would raise ZeroDivisionError without the explicit `== 0` guard."""
        from predictions.ml.trend_backtest import score_confidence_level

        observations = self._pair(1, 'over_25', 5, 5, 0.5, 0.5)

        result = score_confidence_level(observations, 0.80, min_events=0)

        self.assertIsNone(result)


class SeasonalLeakageTests(SimpleTestCase):
    """Phase 3: `predictions.ml.trend_backtest.compare_seasonal_leakage` --
    report-only in-sample (season N) vs out-of-sample (season N+1) leakage
    measurement (spec's trend-calibration-leakage domain, design D5-D7).
    Pure, no DB. Sorted-adjacent-season pairing means match ids only need
    to be unique WITHIN a season's own observation subset.
    """

    @staticmethod
    def _pair(match_id, market, home_hits, away_hits, home_forward, away_forward,
              season, competition_id=1, n=10):
        return [
            {'match_id': match_id, 'market': market, 'side': 'home', 'season': season,
             'competition_id': competition_id, 'hits': home_hits, 'n': n,
             'forward_rate': home_forward},
            {'match_id': match_id, 'market': market, 'side': 'away', 'season': season,
             'competition_id': competition_id, 'hits': away_hits, 'n': n,
             'forward_rate': away_forward},
        ]

    def test_conclusive_positive_gap(self):
        """Season 2023: 15 strong pairs (9/10 vs 1/10), all fire and hit ->
        in-sample lift 1.0. Season 2024: same pairs, but 5 of 15 have their
        forward outcome flipped -> out-of-sample precision 10/15, a
        measurable positive gap (in-sample lift inflated vs out-of-sample,
        the leakage signal). Both sides clear the 10-event threshold."""
        from predictions.ml.trend_backtest import compare_seasonal_leakage

        observations = []
        for i in range(15):
            observations += self._pair(i, 'over_25', 9, 1, 0.9, 0.1, season=2023)
        for i in range(10):
            observations += self._pair(i, 'over_25', 9, 1, 0.9, 0.1, season=2024)
        for i in range(10, 15):
            observations += self._pair(i, 'over_25', 9, 1, 0.1, 0.9, season=2024)

        entries = compare_seasonal_leakage(observations, levels=[0.80], min_events=10, min_matches=10)

        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry['status'], 'ok')
        self.assertIsNone(entry['reason'])
        self.assertEqual(entry['in_sample_season'], 2023)
        self.assertEqual(entry['out_of_sample_season'], 2024)
        self.assertEqual(entry['confidence_level'], 0.80)
        self.assertAlmostEqual(entry['in_sample_lift'], 1.0)
        self.assertAlmostEqual(entry['out_of_sample_lift'], 10 / 15)
        self.assertAlmostEqual(entry['gap'], 1.0 - 10 / 15)
        self.assertEqual(entry['in_sample_events'], 15)
        self.assertEqual(entry['out_of_sample_events'], 15)

    def test_single_season_excluded(self):
        from predictions.ml.trend_backtest import compare_seasonal_leakage

        observations = []
        for i in range(15):
            observations += self._pair(i, 'over_25', 9, 1, 0.9, 0.1, season=2023)

        entries = compare_seasonal_leakage(observations, levels=[0.80], min_events=10, min_matches=10)

        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry['status'], 'inconclusive')
        self.assertEqual(entry['reason'], 'single_season')
        self.assertEqual(entry['in_sample_season'], 2023)
        self.assertIsNone(entry['out_of_sample_season'])

    def test_no_out_of_sample_fires(self):
        """Out-of-sample season's pairs still fire (9/10 vs 1/10) but both
        sides' `forward_rate` is `None` (forward window undersampled) ->
        `score_confidence_level(..., min_events=1)` returns `None`."""
        from predictions.ml.trend_backtest import compare_seasonal_leakage

        observations = []
        for i in range(15):
            observations += self._pair(i, 'over_25', 9, 1, 0.9, 0.1, season=2023)
        for i in range(15):
            observations += self._pair(i, 'over_25', 9, 1, None, None, season=2024)

        entries = compare_seasonal_leakage(observations, levels=[0.80], min_events=10, min_matches=10)

        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry['status'], 'inconclusive')
        self.assertEqual(entry['reason'], 'no_out_of_sample_fires')
        self.assertEqual(entry['out_of_sample_events'], 0)
        self.assertEqual(entry['confidence_level'], 0.80)
        self.assertAlmostEqual(entry['in_sample_lift'], 1.0)

    def test_below_out_of_sample_threshold_still_reports_numbers(self):
        """Only 5 out-of-sample decidable fires -- below the default
        `LEAKAGE_MIN_OUT_OF_SAMPLE_EVENTS=10` reporting-legibility floor --
        still surfaces the real numbers/gap instead of hiding them."""
        from predictions.ml.trend_backtest import compare_seasonal_leakage

        observations = []
        for i in range(15):
            observations += self._pair(i, 'over_25', 9, 1, 0.9, 0.1, season=2023)
        for i in range(5):
            observations += self._pair(i, 'over_25', 9, 1, 0.9, 0.1, season=2024)

        entries = compare_seasonal_leakage(observations, levels=[0.80], min_events=10, min_matches=10)

        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry['status'], 'inconclusive')
        self.assertEqual(entry['reason'], 'out_of_sample_events_below_threshold')
        self.assertEqual(entry['out_of_sample_events'], 5)
        self.assertIsNotNone(entry['gap'])
        self.assertAlmostEqual(entry['out_of_sample_lift'], 1.0)


class SweepConfidenceLevelsTests(SimpleTestCase):
    """Task 4.1: `predictions.ml.trend_backtest.sweep_confidence_levels` --
    pure, no DB. Consumes the extended (`hits`/`n`/`forward_rate`)
    observation shape (design D-8); pairs home/away per `(match_id,
    market)`. Wilson bound goldens for 9/10-vs-1/10 and 8/10-vs-2/10 at
    z=1.2816/1.6449/1.9600 are hand-verified against design D-2's table and
    `WilsonIntervalTests`' own goldens (8/10 @ z=1.96 -> (0.4902, 0.9433)).
    """

    @staticmethod
    def _pair(match_id, market, home_hits, away_hits, home_forward, away_forward, n=10):
        return [
            {'match_id': match_id, 'market': market, 'side': 'home',
             'hits': home_hits, 'n': n, 'forward_rate': home_forward},
            {'match_id': match_id, 'market': market, 'side': 'away',
             'hits': away_hits, 'n': n, 'forward_rate': away_forward},
        ]

    def test_argmax_picks_the_max_lift_level_even_if_not_the_lowest(self):
        """3 "strong" pairs (9/10 vs 1/10) fire at BOTH 0.80 and 0.95 and are
        always hits. 2 "weak" pairs (8/10 vs 2/10) fire at 0.80 ONLY (design
        D-2: overlap at 95%) and are deliberately flipped to MISSES when
        they fire -- dragging 0.80's precision down to 0.6 while 0.95 stays
        at a clean 1.0, so the higher level wins on lift, not merely on
        being the lowest (that's the separate tie-break test below)."""
        from predictions.ml.trend_backtest import sweep_confidence_levels

        observations = []
        for i in range(3):
            observations += self._pair(i, 'over_25', 9, 1, 0.9, 0.1)
        for i in range(2):
            observations += self._pair(100 + i, 'over_25', 8, 2, 0.1, 0.9)

        result = sweep_confidence_levels(observations, levels=[0.80, 0.95], min_events=3)

        self.assertEqual(result['confidence_level'], 0.95)
        self.assertEqual(result['events'], 3)
        self.assertAlmostEqual(result['precision'], 1.0)
        self.assertAlmostEqual(result['baseline_precision'], 0.0)
        self.assertAlmostEqual(result['lift'], 1.0)

    def test_tie_in_lift_picks_the_lower_confidence_level(self):
        """4 pairs that fire identically (9/10 vs 1/10, always hit) at both
        0.80 and 0.90 -> identical precision/lift at both levels -> the tie
        resolves to the lower (less conservative) confidence level."""
        from predictions.ml.trend_backtest import sweep_confidence_levels

        observations = []
        for i in range(4):
            observations += self._pair(i, 'over_25', 9, 1, 0.9, 0.1)

        result = sweep_confidence_levels(observations, levels=[0.90, 0.80], min_events=3)

        self.assertEqual(result['confidence_level'], 0.80)
        self.assertAlmostEqual(result['lift'], 1.0)

    def test_all_levels_below_min_events_returns_none(self):
        from predictions.ml.trend_backtest import sweep_confidence_levels

        observations = self._pair(1, 'over_25', 9, 1, 0.9, 0.1)

        result = sweep_confidence_levels(observations, levels=[0.80, 0.90, 0.95], min_events=5)

        self.assertIsNone(result)

    def test_undecidable_events_excluded_from_precision_numerator_and_denominator(self):
        """A 4th fired pair (9/10 vs 1/10) whose high side's forward window
        is undersampled (`forward_rate=None`) must NOT count as a fire, a
        hit, or a miss -- `events`/`precision` stay exactly what the 3
        decidable pairs alone would produce."""
        from predictions.ml.trend_backtest import sweep_confidence_levels

        observations = []
        for i in range(3):
            observations += self._pair(i, 'over_25', 9, 1, 0.9, 0.1)
        observations += self._pair(200, 'over_25', 9, 1, None, 0.1)

        result = sweep_confidence_levels(observations, levels=[0.80], min_events=3)

        self.assertEqual(result['events'], 3)
        self.assertAlmostEqual(result['precision'], 1.0)


class TrendBacktestNoLeakageTestCase(TestCase):
    """Task 3.2: `collect_trend_observations`'s two leak-proofing invariants
    (spec's No leakage scenario). Distinct from the existing
    `NoLeakageTestCase` above (that one covers `EnhancedFeatureEngineer`'s
    `before_date`-fenced methods) -- this covers `ml/trend_backtest.py`'s
    own, intentionally-duplicated pool/rate logic (see that module's
    docstring for why it doesn't import `api/services.py`).
    """

    @classmethod
    def setUpTestData(cls):
        cls.competition = Competition.objects.create(
            code='TB', name='Test Backtest', country='Testland'
        )
        cls.team_a = Team.objects.create(
            api_id=9401, name='Backtest Team A', short_name='BTA', tla='BTA'
        )
        cls.team_b = Team.objects.create(
            api_id=9402, name='Backtest Team B', short_name='BTB', tla='BTB'
        )

    def test_pool_excludes_leak_matches_at_and_after_cutoff(self):
        """4 hits + 1 miss before CUTOFF -> pool rate 4/5 = 0.8, `>=
        TREND_THRESHOLD` (0.7) -> fired=True for both sides of the evaluated
        match. Two "leak" matches (extreme misses, 0-0) are added: one AT
        the evaluated match's own `utc_date` (proves the pool query is
        strictly `<`, not `<=`), one strictly AFTER it. If either leaked
        into the pool, the rate would drop to 4/6 = 0.667 < 0.7 and flip
        `fired` to False -- the assertion below proves neither does.
        """
        from predictions.ml.trend_backtest import collect_trend_observations

        cutoff = timezone.make_aware(datetime(2024, 2, 1))
        pool_scores = [(2, 1), (1, 2), (2, 0), (3, 1), (1, 3)]  # 4 hits (>=3), 1 miss (<3)
        for i, (home_score, away_score) in enumerate(pool_scores):
            make_match(
                self.competition, self.team_a, self.team_b,
                cutoff - timedelta(days=(len(pool_scores) - i) * 5),
                home_score=home_score, away_score=away_score,
            )

        evaluated_match = make_match(
            self.competition, self.team_a, self.team_b, cutoff,
            home_score=0, away_score=1,  # total=1 -> over_25 miss (ground truth)
        )

        # Leak at the exact same instant as the evaluated match (different match).
        make_match(
            self.competition, self.team_b, self.team_a, cutoff,
            home_score=0, away_score=0,
        )
        # Leak strictly after the evaluated match.
        make_match(
            self.competition, self.team_a, self.team_b, cutoff + timedelta(days=1),
            home_score=0, away_score=0,
        )

        observations = collect_trend_observations(
            cutoff - timedelta(days=40), cutoff + timedelta(days=2),
            competitions=['TB'], markets=['over_25'],
        )
        own = [o for o in observations if o['match_id'] == evaluated_match.id]

        self.assertEqual(len(own), 2)  # home + away side
        for obs in own:
            self.assertTrue(obs['fired'], obs)  # unaffected by either leak match
            self.assertFalse(obs['hit'])  # evaluated match's own result: total_goals=1

    def test_ground_truth_uses_the_evaluated_matchs_own_result_not_a_later_match(self):
        """Evaluated match itself is a HIT (total_goals=3). A later match
        (strictly after it) is an extreme MISS (0-0) -- proving `hit` is
        never read from a forward window/later match, only from the
        evaluated match's own result."""
        from predictions.ml.trend_backtest import collect_trend_observations

        cutoff = timezone.make_aware(datetime(2024, 3, 1))
        for i in range(5):  # enough pool for a decidable `fired` state
            make_match(
                self.competition, self.team_a, self.team_b,
                cutoff - timedelta(days=(5 - i) * 5),
                home_score=2, away_score=1,
            )

        evaluated_match = make_match(
            self.competition, self.team_a, self.team_b, cutoff,
            home_score=2, away_score=1,  # total=3 -> over_25 hit (ground truth)
        )
        make_match(  # later match: opposite outcome, must not leak into `hit`
            self.competition, self.team_a, self.team_b, cutoff + timedelta(days=3),
            home_score=0, away_score=0,
        )

        observations = collect_trend_observations(
            cutoff - timedelta(days=40), cutoff + timedelta(days=4),
            competitions=['TB'], markets=['over_25'],
        )
        own = [o for o in observations if o['match_id'] == evaluated_match.id]

        self.assertEqual(len(own), 2)
        for obs in own:
            self.assertTrue(obs['hit'])


class BacktestTrendsCommandTests(TestCase):
    """Tasks 3.4/3.5: `backtest_trends` command wiring -- JSON output shape
    for sufficient data, and the `--min-events` gate excluding under-sampled
    (market, competition) pairs without raising (spec's Insufficient data
    gate scenario)."""

    @classmethod
    def setUpTestData(cls):
        cls.competition = Competition.objects.create(
            code='T1', name='Test One', country='Testland'
        )
        cls.team_a = Team.objects.create(
            api_id=9501, name='Cmd Team A', short_name='CTA1', tla='CT1'
        )
        cls.team_b = Team.objects.create(
            api_id=9502, name='Cmd Team B', short_name='CTB1', tla='CT2'
        )

        pool_dates = [datetime(2024, 1, d) for d in (1, 3, 5, 7, 9)]
        for date in pool_dates:
            make_match(
                cls.competition, cls.team_a, cls.team_b, timezone.make_aware(date),
                home_score=3, away_score=1,  # total=4 -> over_25/over_15/btts all hit
            )
        cls.evaluated_match = make_match(
            cls.competition, cls.team_a, cls.team_b,
            timezone.make_aware(datetime(2024, 1, 11)),
            home_score=1, away_score=0,  # total=1 -> all three markets miss
        )

    def _run(self, **extra_options):
        from io import StringIO
        import json

        out = StringIO()
        call_command(
            'backtest_trends', start_date='2024-01-01', end_date='2024-01-11',
            json=True, stdout=out, **extra_options,
        )
        return json.loads(out.getvalue())

    def test_sufficient_data_reports_lift_precision_baseline(self):
        report = self._run(min_events=2)

        entry = report['over_25'][str(self.competition.id)]
        self.assertEqual(entry['events'], 2)
        self.assertEqual(entry['fired_events'], 2)
        self.assertEqual(entry['baseline'], 0.0)
        self.assertEqual(entry['precision'], 0.0)
        self.assertEqual(entry['lift'], 0.0)

    def test_insufficient_events_excluded_without_error(self):
        report = self._run(min_events=20)

        # Task 4.7 additive change: `confidence_calibration` (G) is now always
        # present in JSON output, even empty -- this fixture's single evaluated
        # match never reaches the default `--min-matches` gate (1 < 30).
        self.assertEqual(report, {'confidence_calibration': {}})


class ResolveTrendConfidenceTests(TestCase):
    """Task 4.3: `predictions.ml.trend_confidence.resolve_trend_confidence` --
    3-tier fallback mirroring `ml/gaussian_params.py::_resolve_tier`'s shape."""

    @classmethod
    def setUpTestData(cls):
        cls.competition = Competition.objects.create(
            code='RC', name='Resolve Confidence', country='Testland'
        )
        cls.uncalibrated_competition = Competition.objects.create(
            code='RC2', name='Uncalibrated Competition', country='Testland'
        )

    def test_competition_season_row_wins_over_competition_wide_row(self):
        from predictions.ml.trend_confidence import resolve_trend_confidence

        TrendCalibrationParams.objects.create(
            competition=self.competition, season=None, confidence_level=0.85,
            precision=0.7, baseline_precision=0.5, lift=0.2, events=40, matches_evaluated=80,
        )
        TrendCalibrationParams.objects.create(
            competition=self.competition, season=2024, confidence_level=0.90,
            precision=0.8, baseline_precision=0.5, lift=0.3, events=30, matches_evaluated=50,
        )

        confidence, z, scope = resolve_trend_confidence(self.competition, 2024)

        self.assertEqual(confidence, 0.90)
        self.assertAlmostEqual(z, 1.6449, places=4)
        self.assertEqual(scope, 'competition_season')

    def test_falls_back_to_competition_wide_row_when_no_season_row(self):
        from predictions.ml.stats import z_for_confidence
        from predictions.ml.trend_confidence import resolve_trend_confidence

        TrendCalibrationParams.objects.create(
            competition=self.competition, season=None, confidence_level=0.85,
            precision=0.7, baseline_precision=0.5, lift=0.2, events=40, matches_evaluated=80,
        )

        confidence, z, scope = resolve_trend_confidence(self.competition, 2025)

        self.assertEqual(confidence, 0.85)
        self.assertAlmostEqual(z, z_for_confidence(0.85), places=6)
        self.assertEqual(scope, 'competition')

    def test_no_row_returns_default(self):
        from predictions.ml.stats import DEFAULT_TREND_CONFIDENCE, Z_80
        from predictions.ml.trend_confidence import resolve_trend_confidence

        confidence, z, scope = resolve_trend_confidence(self.uncalibrated_competition, 2024)

        self.assertEqual(confidence, DEFAULT_TREND_CONFIDENCE)
        self.assertEqual(z, Z_80)
        self.assertEqual(scope, 'default')


class BacktestTrendsPersistenceTests(TestCase):
    """Task 4.6: `--persist --confirm` (G) persistence gate -- spec's
    Confidence calibration persistence gate requirement. `sweep_confidence_levels`
    is mocked to a fixed qualifying result so this isolates the command's
    write-gate wiring (both-flags-required, upsert-not-duplicate) from the
    sweep's own math (already covered by `SweepConfidenceLevelsTests`).
    Reuses `BacktestTrendsCommandTests`' fixture shape: 5 pool matches +
    1 evaluated match, over_25 always fires -- `--min-matches 1` only needs
    that one evaluated match's distinct `match_id` to pass the gate.
    """

    @classmethod
    def setUpTestData(cls):
        cls.competition = Competition.objects.create(
            code='T2', name='Test Persistence', country='Testland'
        )
        cls.team_a = Team.objects.create(
            api_id=9601, name='Persist Team A', short_name='PTA1', tla='PT1'
        )
        cls.team_b = Team.objects.create(
            api_id=9602, name='Persist Team B', short_name='PTB1', tla='PT2'
        )

        pool_dates = [datetime(2024, 1, d) for d in (1, 3, 5, 7, 9)]
        for date in pool_dates:
            make_match(
                cls.competition, cls.team_a, cls.team_b, timezone.make_aware(date),
                home_score=3, away_score=1,
            )
        cls.evaluated_match = make_match(
            cls.competition, cls.team_a, cls.team_b,
            timezone.make_aware(datetime(2024, 1, 11)),
            home_score=1, away_score=0,
        )

    @staticmethod
    def _sweep_result(confidence_level=0.90):
        return {
            'confidence_level': confidence_level, 'z': 1.6449,
            'precision': 0.8, 'baseline_precision': 0.5, 'lift': 0.3,
            'events': 25, 'matches_evaluated': 40,
        }

    def _run(self, **extra_options):
        from io import StringIO

        out = StringIO()
        call_command(
            'backtest_trends', start_date='2024-01-01', end_date='2024-01-11',
            min_matches=1, stdout=out, **extra_options,
        )
        return out

    def _patched_sweep(self, **kwargs):
        return mock.patch(
            'predictions.management.commands.backtest_trends.sweep_confidence_levels',
            return_value=self._sweep_result(**kwargs),
        )

    def test_persist_and_confirm_together_writes_exactly_one_row(self):
        with self._patched_sweep():
            self._run(persist=True, confirm=True)

        self.assertEqual(TrendCalibrationParams.objects.count(), 1)
        row = TrendCalibrationParams.objects.get(competition=self.competition, season=None)
        self.assertEqual(row.confidence_level, 0.90)
        self.assertEqual(row.events, 25)

    def test_rerun_upserts_instead_of_duplicating(self):
        with self._patched_sweep(confidence_level=0.90):
            self._run(persist=True, confirm=True)
        with self._patched_sweep(confidence_level=0.85):
            self._run(persist=True, confirm=True)

        self.assertEqual(TrendCalibrationParams.objects.count(), 1)
        row = TrendCalibrationParams.objects.get(competition=self.competition, season=None)
        self.assertEqual(row.confidence_level, 0.85)

    def test_persist_alone_without_confirm_writes_nothing(self):
        with self._patched_sweep():
            self._run(persist=True)

        self.assertEqual(TrendCalibrationParams.objects.count(), 0)

    def test_no_flags_writes_nothing(self):
        with self._patched_sweep():
            self._run()

        self.assertEqual(TrendCalibrationParams.objects.count(), 0)


class BacktestTrendsSeasonTests(TestCase):
    """Phase 1: `--season` scopes the observation pool used by both A and G
    (spec's Confidence calibration persistence gate and season scope
    requirement, D1/D2) and threads into persistence/the sweep table's tier
    marker. Two independent team pairs keep season=2023 and season=2024
    observations isolated -- only the pair's own evaluated match (5 prior
    pool matches, enough for TREND_MIN_SAMPLE=5) produces a decidable
    `fired` observation; earlier pool matches lack enough prior history.
    """

    @classmethod
    def setUpTestData(cls):
        cls.competition = Competition.objects.create(
            code='T3', name='Test Season', country='Testland'
        )
        cls.team_a1 = Team.objects.create(
            api_id=9701, name='Season A1', short_name='SA1', tla='SA1'
        )
        cls.team_a2 = Team.objects.create(
            api_id=9702, name='Season A2', short_name='SA2', tla='SA2'
        )
        cls.team_b1 = Team.objects.create(
            api_id=9703, name='Season B1', short_name='SB1', tla='SB1'
        )
        cls.team_b2 = Team.objects.create(
            api_id=9704, name='Season B2', short_name='SB2', tla='SB2'
        )

        pool_dates = [datetime(2024, 1, d) for d in (1, 3, 5, 7, 9)]
        for date in pool_dates:
            make_match(
                cls.competition, cls.team_a1, cls.team_a2, timezone.make_aware(date),
                season=2023, home_score=3, away_score=1,
            )
        cls.match_2023 = make_match(
            cls.competition, cls.team_a1, cls.team_a2,
            timezone.make_aware(datetime(2024, 1, 11)), season=2023,
            home_score=1, away_score=0,
        )

        for date in pool_dates:
            make_match(
                cls.competition, cls.team_b1, cls.team_b2, timezone.make_aware(date),
                season=2024, home_score=3, away_score=1,
            )
        cls.match_2024 = make_match(
            cls.competition, cls.team_b1, cls.team_b2,
            timezone.make_aware(datetime(2024, 1, 11)), season=2024,
            home_score=1, away_score=0,
        )

    @staticmethod
    def _sweep_result(confidence_level=0.90):
        return {
            'confidence_level': confidence_level, 'z': 1.6449,
            'precision': 0.8, 'baseline_precision': 0.5, 'lift': 0.3,
            'events': 25, 'matches_evaluated': 40,
        }

    def _patched_sweep(self, **kwargs):
        return mock.patch(
            'predictions.management.commands.backtest_trends.sweep_confidence_levels',
            return_value=self._sweep_result(**kwargs),
        )

    def _run_json(self, **extra_options):
        from io import StringIO
        import json

        out = StringIO()
        call_command(
            'backtest_trends', start_date='2024-01-01', end_date='2024-01-11',
            json=True, stdout=out, **extra_options,
        )
        return json.loads(out.getvalue())

    def _run(self, **extra_options):
        from io import StringIO

        out = StringIO()
        call_command(
            'backtest_trends', start_date='2024-01-01', end_date='2024-01-11',
            stdout=out, **extra_options,
        )
        return out

    def test_season_filters_observation_pool(self):
        report = self._run_json(min_events=2, season=2024)

        entry = report['over_25'][str(self.competition.id)]
        self.assertEqual(entry['events'], 2)  # only match_2024's home+away sides

    def test_season_persist_writes_dated_row(self):
        with self._patched_sweep():
            self._run(min_matches=1, min_events=2, season=2024, persist=True, confirm=True)

        self.assertEqual(TrendCalibrationParams.objects.count(), 1)
        row = TrendCalibrationParams.objects.get(competition=self.competition, season=2024)
        self.assertEqual(row.confidence_level, 0.90)
        self.assertEqual(TrendCalibrationParams.objects.filter(season__isnull=True).count(), 0)

    def test_omitted_season_byte_identical(self):
        report = self._run_json(min_events=2)
        entry = report['over_25'][str(self.competition.id)]
        self.assertEqual(entry['events'], 4)  # both seasons' evaluated matches, unfiltered pool

        with self._patched_sweep():
            self._run(min_matches=1, min_events=2, persist=True, confirm=True)
        row = TrendCalibrationParams.objects.get(competition=self.competition)
        self.assertIsNone(row.season)

    def test_tier_marker_in_table_header(self):
        from io import StringIO

        out_tier1 = StringIO()
        call_command(
            'backtest_trends', start_date='2024-01-01', end_date='2024-01-11',
            season=2024, min_events=2, stdout=out_tier1,
        )
        self.assertIn('tier 1, season=2024', out_tier1.getvalue())

        out_tier2 = StringIO()
        call_command(
            'backtest_trends', start_date='2024-01-01', end_date='2024-01-11',
            min_events=2, stdout=out_tier2,
        )
        self.assertIn('tier 2, all seasons', out_tier2.getvalue())

    def test_calibration_scope_key_only_under_season(self):
        report_with_season = self._run_json(min_events=2, season=2024)
        self.assertEqual(report_with_season['calibration_scope'], {'season': 2024})

        report_without_season = self._run_json(min_events=2)
        self.assertNotIn('calibration_scope', report_without_season)


class BacktestTrendsLeakageReportTests(TestCase):
    """Phase 4: `--leakage-report` CLI wiring (spec's
    trend-calibration-leakage domain) -- report-only, never persists;
    guarded against combination with `--season` (a single season can't
    produce a season pair). Single team pair repeating the identical
    fixture across 2023/2024 keeps this focused on wiring, not the sweep's
    own math (already covered by `SeasonalLeakageTests`).
    """

    @classmethod
    def setUpTestData(cls):
        cls.competition = Competition.objects.create(
            code='T4', name='Test Leakage', country='Testland'
        )
        cls.team_a1 = Team.objects.create(
            api_id=9801, name='Leak A1', short_name='LA1', tla='LKA'
        )
        cls.team_a2 = Team.objects.create(
            api_id=9802, name='Leak A2', short_name='LA2', tla='LKB'
        )

        for date in (datetime(2023, 1, d) for d in (1, 3, 5, 7, 9, 11)):
            make_match(
                cls.competition, cls.team_a1, cls.team_a2, timezone.make_aware(date),
                season=2023, home_score=3, away_score=1,
            )
        for date in (datetime(2024, 1, d) for d in (1, 3, 5, 7, 9, 11)):
            make_match(
                cls.competition, cls.team_a1, cls.team_a2, timezone.make_aware(date),
                season=2024, home_score=3, away_score=1,
            )

    def _run(self, **extra_options):
        from io import StringIO

        out = StringIO()
        call_command(
            'backtest_trends', start_date='2023-01-01', end_date='2024-01-11',
            stdout=out, **extra_options,
        )
        return out.getvalue()

    def _run_json(self, **extra_options):
        from io import StringIO
        import json

        out = StringIO()
        call_command(
            'backtest_trends', start_date='2023-01-01', end_date='2024-01-11',
            json=True, stdout=out, **extra_options,
        )
        return json.loads(out.getvalue())

    def test_leakage_report_prints_per_pair_line_and_summary_writes_nothing(self):
        output = self._run(leakage_report=True, min_matches=1, min_events=1)

        self.assertIn('Seasonal leakage report', output)
        self.assertIn('T4', output)
        self.assertTrue('Conclusive pairs' in output or 'Insufficient evidence' in output)
        self.assertEqual(TrendCalibrationParams.objects.count(), 0)

    def test_season_and_leakage_report_together_raises(self):
        with self.assertRaises(CommandError):
            self._run(season=2024, leakage_report=True)

    def test_leakage_report_json_includes_leakage_and_coverage_keys(self):
        report = self._run_json(leakage_report=True, min_matches=1, min_events=1)

        self.assertIn('leakage_report', report)
        self.assertIn('data_coverage', report)
        self.assertNotIn('calibration_scope', report)


class BacktestTrendsDataCoverageTests(TestCase):
    """Phase 4: `--data-coverage` CLI wiring (spec's Data-volume coverage
    check requirement) -- per-competition/season match+event counts,
    verified rather than assumed."""

    @classmethod
    def setUpTestData(cls):
        cls.competition = Competition.objects.create(
            code='T5', name='Test Coverage', country='Testland'
        )
        cls.team_a = Team.objects.create(
            api_id=9901, name='Cov A', short_name='CVA', tla='CVA'
        )
        cls.team_b = Team.objects.create(
            api_id=9902, name='Cov B', short_name='CVB', tla='CVB'
        )

        for date in (datetime(2024, 1, 1), datetime(2024, 1, 3), datetime(2024, 1, 5)):
            make_match(
                cls.competition, cls.team_a, cls.team_b, timezone.make_aware(date),
                season=2024, home_score=3, away_score=1,
            )

    def _run_json(self, **extra_options):
        from io import StringIO
        import json

        out = StringIO()
        call_command(
            'backtest_trends', start_date='2024-01-01', end_date='2024-01-05',
            json=True, stdout=out, **extra_options,
        )
        return json.loads(out.getvalue())

    def test_data_coverage_emits_per_competition_season_match_counts(self):
        report = self._run_json(min_events=2, data_coverage=True)

        rows = report['data_coverage']
        row = next(r for r in rows if r['competition_code'] == 'T5' and r['season'] == 2024)
        self.assertEqual(row['matches'], 3)
        self.assertIn('events', row)

    def test_data_coverage_omitted_by_default(self):
        report = self._run_json(min_events=2)

        self.assertNotIn('data_coverage', report)


class ForecastScoringResolveOutcomeTests(SimpleTestCase):
    """Pure outcome resolution for forecast-accuracy tracking (change A)."""

    def test_1x2_hit_and_miss(self):
        facts = {'result': 'H'}
        self.assertEqual(resolve_outcome('1x2', 'home', None, facts), 1)
        self.assertEqual(resolve_outcome('1x2', 'draw', None, facts), 0)
        self.assertEqual(resolve_outcome('1x2', 'away', None, facts), 0)

    def test_1x2_void_without_result(self):
        self.assertIsNone(resolve_outcome('1x2', 'home', None, {}))

    def test_btts(self):
        self.assertEqual(resolve_outcome('btts', 'yes', None, {'both_teams_scored': True}), 1)
        self.assertEqual(resolve_outcome('btts', 'no', None, {'both_teams_scored': True}), 0)
        self.assertIsNone(resolve_outcome('btts', 'yes', None, {}))

    def test_over_under(self):
        self.assertEqual(resolve_outcome('over_under_goals', 'over', 2.5, {'total_goals': 3}), 1)
        self.assertEqual(resolve_outcome('over_under_goals', 'under', 2.5, {'total_goals': 3}), 0)
        self.assertEqual(resolve_outcome('over_under_goals', 'over', 2.5, {'total_goals': 2}), 0)
        self.assertIsNone(resolve_outcome('over_under_goals', 'over', 2.5, {}))
        self.assertIsNone(resolve_outcome('over_under_goals', 'over', None, {'total_goals': 3}))

    def test_corners_and_shots_use_their_own_total(self):
        self.assertEqual(resolve_outcome('over_under_corners', 'over', 9.5, {'total_corners': 10}), 1)
        self.assertEqual(resolve_outcome('over_under_shots', 'over', 22.5, {'total_shots': 24}), 1)
        self.assertEqual(resolve_outcome('over_under_shots', 'under', 22.5, {'total_shots': 24}), 0)

    def test_handicap_home_covers_when_diff_above_line(self):
        self.assertEqual(resolve_outcome('handicap', 'home', -0.5, {'goal_diff': 1}), 1)
        self.assertEqual(resolve_outcome('handicap', 'away', -0.5, {'goal_diff': 1}), 0)
        self.assertEqual(resolve_outcome('handicap', 'home', -0.5, {'goal_diff': -1}), 0)
        self.assertEqual(resolve_outcome('handicap', 'away', -0.5, {'goal_diff': -1}), 1)
        self.assertIsNone(resolve_outcome('handicap', 'home', -0.5, {}))

    def test_unknown_market_void(self):
        self.assertIsNone(resolve_outcome('nonsense', 'over', 1.5, {'total_goals': 3}))


class ForecastScoringAggregateTests(SimpleTestCase):
    """Brier/log-loss/accuracy over resolved pairs (change A)."""

    def test_brier_perfect_and_worst(self):
        self.assertAlmostEqual(brier([(1.0, 1), (0.0, 0)]), 0.0)
        self.assertAlmostEqual(brier([(1.0, 0), (0.0, 1)]), 1.0)

    def test_brier_none_without_resolved_pairs(self):
        self.assertIsNone(brier([(0.7, None), (0.4, None)]))
        self.assertIsNone(brier([]))

    def test_logloss_never_infinite_on_certain_predictions(self):
        value = logloss([(1.0, 1), (0.0, 0)])
        self.assertIsNotNone(value)
        self.assertAlmostEqual(value, 0.0, places=6)

    def test_logloss_punishes_certain_wrong(self):
        wrong = logloss([(0.99, 0)])
        self.assertGreater(wrong, 2.0)

    def test_accuracy_threshold(self):
        pairs = [(0.9, 1), (0.8, 1), (0.2, 0), (0.1, 1)]  # last one wrong
        self.assertAlmostEqual(accuracy(pairs), 0.75)

    def test_accuracy_none_without_resolved(self):
        self.assertIsNone(accuracy([(0.5, None)]))

    def test_accuracy_argmax_counts_one_per_group(self):
        groups = [
            [('home', 0.6, 1), ('draw', 0.2, 0), ('away', 0.2, 0)],  # hit
            [('home', 0.3, 0), ('draw', 0.4, 1), ('away', 0.3, 0)],  # hit (draw argmax)
            [('home', 0.5, 0), ('draw', 0.3, 0), ('away', 0.2, 0)],  # miss
            [('home', 0.5, None), ('draw', 0.3, 0), ('away', 0.2, 0)],  # unresolved -> skipped
        ]
        self.assertAlmostEqual(accuracy_argmax(groups), 2 / 3)

    def test_accuracy_argmax_tie_picks_first_max(self):
        # Deterministic: a probability tie resolves to the first selection in
        # the group (Python max semantics) -- documented so the scorer never
        # silently changes which outcome counts.
        groups = [
            [('home', 0.4, 0), ('draw', 0.4, 1), ('away', 0.2, 0)],  # picks home -> miss
        ]
        self.assertAlmostEqual(accuracy_argmax(groups), 0.0)

    def test_accuracy_argmax_none_when_no_resolvable_group(self):
        self.assertIsNone(accuracy_argmax([[('home', 0.5, None)]]))
        self.assertIsNone(accuracy_argmax([]))


class ForecastSnapshotProjectionTests(TestCase):
    """Engine -> rows projection (change A): line sets, counts, anti-drift."""

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.home = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.away = Team.objects.create(name='Away FC', short_name='AFC', tla='AFC')
        self.match = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.home, away_team=self.away,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='SCHEDULED',
        )

    def test_gaussian_rows_count_and_markets(self):
        from predictions.ml.forecast_snapshot import SNAPSHOT_LINES, gaussian_rows

        rows = gaussian_rows(self.match)

        # 3 (1x2) + 3x2 (goals) + 3x2 (corners) + 2x2 (shots) + 3x2 (cards)
        # + 2 (btts) + 4x2 (handicap)
        self.assertEqual(len(rows), 3 + 6 + 6 + 4 + 6 + 2 + 8)
        keys = {row['market_key'] for row in rows}
        self.assertEqual(
            keys,
            {'1x2', 'over_under_goals', 'over_under_corners', 'over_under_shots',
             'over_under_cards', 'btts', 'handicap'},
        )
        handicap_lines = {row['line'] for row in rows if row['market_key'] == 'handicap'}
        self.assertEqual(handicap_lines, set(SNAPSHOT_LINES['handicap']))

    def test_gaussian_matches_view_build_row_anti_drift(self):
        """Anti-drift (spec): snapshot rows == what GaussianPredictionViewSet
        serves for the same match, on the shared default lines."""
        from predictions.ml.forecast_snapshot import gaussian_rows

        params = gaussian_params.params_for_match(self.match)
        view_markets = {
            '1x2': gaussian_markets.three_way_probabilities(
                params['goal_diff']['mu'], params['goal_diff']['sigma'],
            ),
            'over_under_goals': {
                line: gaussian_markets.over_probability(line, params['goal_total']['mu'], params['goal_total']['sigma'])
                for line in (1.5, 2.5, 3.5)
            },
            'over_under_corners': {
                line: gaussian_markets.over_probability(line, params['corners_total']['mu'], params['corners_total']['sigma'])
                for line in (8.5, 9.5, 10.5)
            },
            'over_under_shots': {
                line: gaussian_markets.over_probability(line, params['shots_total']['mu'], params['shots_total']['sigma'])
                for line in (22.5, 24.5)
            },
            'over_under_cards': {
                line: gaussian_markets.over_probability(line, params['cards_total']['mu'], params['cards_total']['sigma'])
                for line in (2.5, 3.5, 4.5)
            },
            'btts': gaussian_markets.btts_probability(
                params['goal_total']['mu'], params['goal_diff']['mu'],
                params['goal_total']['sigma'], params['goal_diff']['sigma'],
                params['goal_diff']['rho'],
            ),
            'handicap': {
                line: gaussian_markets.handicap_probabilities(line, params['goal_diff']['mu'], params['goal_diff']['sigma'])['home']
                for line in (-1.5, -0.5, 0.5, 1.5)
            },
        }

        for row in gaussian_rows(self.match):
            if row['market_key'] == '1x2':
                expected = view_markets['1x2'][row['selection']]
            elif row['market_key'] == 'btts':
                expected = view_markets['btts'] if row['selection'] == 'yes' else 1.0 - view_markets['btts']
            elif row['market_key'] == 'handicap':
                expected = view_markets['handicap'][row['line']] if row['selection'] == 'home' else 1.0 - view_markets['handicap'][row['line']]
            else:
                expected = view_markets[row['market_key']][row['line']] if row['selection'] == 'over' else 1.0 - view_markets[row['market_key']][row['line']]
            self.assertAlmostEqual(row['probability'], expected, places=10)

    def test_ensemble_rows_copy_prediction_values(self):
        from predictions.ml.forecast_snapshot import ensemble_rows

        pred = Prediction.objects.create(
            match=self.match,
            prob_home=0.5, prob_draw=0.3, prob_away=0.2,
            prob_over_25=0.6, prob_btts=0.4,
            prob_over_95_corners=0.7, prob_over_105_corners=0.3,
            model_version='v1',
        )

        rows = ensemble_rows(pred)

        by_key = {(r['market_key'], r['line'], r['selection']): r['probability'] for r in rows}
        self.assertEqual(by_key[('1x2', None, 'home')], 0.5)
        self.assertEqual(by_key[('1x2', None, 'draw')], 0.3)
        self.assertEqual(by_key[('1x2', None, 'away')], 0.2)
        self.assertEqual(by_key[('over_under_goals', 2.5, 'over')], 0.6)
        self.assertEqual(by_key[('over_under_goals', 2.5, 'under')], 0.4)
        self.assertEqual(by_key[('btts', None, 'yes')], 0.4)
        self.assertEqual(by_key[('btts', None, 'no')], 0.6)
        self.assertEqual(by_key[('over_under_corners', 9.5, 'over')], 0.7)
        self.assertEqual(by_key[('over_under_corners', 10.5, 'under')], 0.7)
        self.assertEqual(len(rows), 11)

    def test_ensemble_rows_omit_null_markets(self):
        from predictions.ml.forecast_snapshot import ensemble_rows

        pred = Prediction.objects.create(
            match=self.match,
            prob_home=0.5, prob_draw=0.3, prob_away=0.2,
        )

        rows = ensemble_rows(pred)

        self.assertEqual(len(rows), 3)  # only 1x2
        keys = {r['market_key'] for r in rows}
        self.assertEqual(keys, {'1x2'})

    def test_market_rows_devig_1x2_and_over_under(self):
        from predictions.ml.forecast_snapshot import market_rows

        odds = MatchOddsApiFootball.objects.create(
            match=self.match,
            fetched_at=timezone.now(),
            pinnacle_home=2.0, pinnacle_draw=3.5, pinnacle_away=3.8,
            pinnacle_over25=1.8, pinnacle_under25=2.0,
        )

        rows = market_rows(odds)

        by_key = {(r['market_key'], r['line'], r['selection']): r['probability'] for r in rows}
        self.assertIn(('1x2', None, 'home'), by_key)
        self.assertIn(('1x2', None, 'draw'), by_key)
        self.assertIn(('1x2', None, 'away'), by_key)
        self.assertIn(('over_under_goals', 2.5, 'over'), by_key)
        self.assertIn(('over_under_goals', 2.5, 'under'), by_key)
        self.assertAlmostEqual(sum(by_key[k] for k in by_key if k[0] == '1x2'), 1.0)
        self.assertAlmostEqual(sum(by_key[k] for k in by_key if k[0] == 'over_under_goals'), 1.0)
        self.assertEqual(len(rows), 5)  # Pinnacle book wins

    def test_market_rows_empty_without_odds(self):
        from predictions.ml.forecast_snapshot import market_rows

        odds = MatchOddsApiFootball.objects.create(match=self.match, fetched_at=timezone.now())
        self.assertEqual(market_rows(odds), [])


class ForecastSnapshotPersistenceTests(TestCase):
    """Snapshot + probability persistence semantics (change A spec):
    immutability of `probability`, unique (match, engine)."""

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.home = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.away = Team.objects.create(name='Away FC', short_name='AFC', tla='AFC')
        self.match = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.home, away_team=self.away,
            utc_date=timezone.make_aware(datetime(2026, 9, 1, 15, 0)),
            status='SCHEDULED',
        )

    def _snapshot(self, engine='gaussian'):
        snapshot = ForecastSnapshot.objects.create(
            match=self.match, engine=engine, minutes_to_kickoff=60,
        )
        ForecastProbability.objects.create(
            snapshot=snapshot, market_key='1x2', line=None,
            selection='home', probability=0.5,
        )
        return snapshot

    def test_probability_is_immutable_across_scoring(self):
        from predictions.ml.forecast_scoring import resolve_outcome

        snapshot = self._snapshot()
        row = snapshot.probabilities.get(selection='home')
        original = row.probability

        row.outcome = resolve_outcome('1x2', 'home', None, {'result': 'H'})
        row.resolution_status = 'scored'
        row.save()

        row.refresh_from_db()
        self.assertEqual(row.probability, original)  # scorer never touches it

    def test_unique_match_engine_violation_raises(self):
        self._snapshot()
        from django.db import IntegrityError
        with self.assertRaises(IntegrityError):
            self._snapshot()

    def test_resolution_status_defaults_pending(self):
        snapshot = self._snapshot()
        row = snapshot.probabilities.get()
        self.assertEqual(row.resolution_status, 'pending')
        self.assertIsNone(row.outcome)
class UpdateEloRatingsCommandTest(TestCase):
    """`update_elo_ratings` (change B): writes BOTH Elo variants from
    FINISHED matches in chronological order; idempotent incremental cursor;
    leakage fence (last_match_date >= before_date) respected."""

    def setUp(self):
        self.comp = Competition.objects.create(
            code='PL', name='Premier League', country='England', current_season=2024,
        )
        self.home = Team.objects.create(name='Home FC', short_name='HFC', tla='HFC')
        self.away = Team.objects.create(name='Away FC', short_name='AFC', tla='AFC')
        self.base = timezone.make_aware(datetime(2026, 8, 1, 15, 0))

    def _finished(self, days_ago, home_score, away_score, season=2024):
        return Match.objects.create(
            competition=self.comp, season=season,
            home_team=self.home, away_team=self.away,
            utc_date=self.base - timedelta(days=days_ago),
            status='FINISHED', home_score=home_score, away_score=away_score,
        )

    def test_writes_both_variants_with_expected_scores(self):
        self._finished(10, 2, 0)

        call_command('update_elo_ratings')

        self.assertEqual(EloRating.objects.filter(season=None).count(), 2)   # persistent
        self.assertEqual(EloRating.objects.filter(season=2024).count(), 2)   # season
        home_persistent = EloRating.objects.get(team=self.home, competition=self.comp, season=None)
        self.assertEqual(home_persistent.matches_played, 1)
        self.assertGreater(home_persistent.rating, 1500.0)  # favorite won
        self.assertEqual(home_persistent.last_match_date, self.base - timedelta(days=10))

    def test_momentum_window_and_peak_lowest(self):
        # Winner alternates: home wins, then away wins, then home wins big.
        self._finished(10, 2, 0)
        self._finished(8, 0, 3)
        self._finished(6, 4, 1)

        call_command('update_elo_ratings')

        home = EloRating.objects.get(team=self.home, competition=self.comp, season=None)
        import json as _json
        self.assertEqual(len(_json.loads(home.last_5_ratings)), 3)
        self.assertEqual(home.peak_rating, max(_json.loads(home.last_5_ratings)))
        self.assertGreater(home.matches_played, 1)

    def test_idempotent_rerun_applies_each_match_once(self):
        self._finished(10, 2, 0)
        self._finished(5, 0, 1)

        call_command('update_elo_ratings')
        home_first = EloRating.objects.get(team=self.home, competition=self.comp, season=None)
        rating_after_first_run = home_first.rating
        matches_first_run = home_first.matches_played

        call_command('update_elo_ratings')  # cursor: nothing after last_match_date

        home_second = EloRating.objects.get(team=self.home, competition=self.comp, season=None)
        self.assertEqual(home_second.rating, rating_after_first_run)
        self.assertEqual(home_second.matches_played, matches_first_run)

    def test_incremental_after_backfill(self):
        self._finished(10, 2, 0)  # backfilled by run 1
        call_command('update_elo_ratings')

        new_match = self._finished(2, 1, 1)  # after the cursor
        call_command('update_elo_ratings')

        home = EloRating.objects.get(team=self.home, competition=self.comp, season=None)
        self.assertEqual(home.matches_played, 2)
        self.assertEqual(home.last_match_date, new_match.utc_date)

    def test_leakage_fence_keeps_ratings_out_of_own_past(self):
        """The Elo fence (`last_match_date >= before_date` -> default 1500)
        means a match at the SAME timestamp as an update must not see that
        update's rating. The command's strict `utc_date__gt` cursor makes
        same-timestamp matches impossible to double-apply."""
        self._finished(5, 2, 0)
        call_command('update_elo_ratings')

        # A second match at the SAME utc_date must NOT be processed by the
        # incremental run (cursor is >=, so strictly-after only).
        same_timestamp = Match.objects.create(
            competition=self.comp, season=2024,
            home_team=self.away, away_team=self.home,
            utc_date=self.base - timedelta(days=5),  # same as the first
            status='FINISHED', home_score=1, away_score=0,
        )
        call_command('update_elo_ratings')

        away = EloRating.objects.get(team=self.away, competition=self.comp, season=None)
        self.assertEqual(away.matches_played, 1)  # only from the first run

    def test_dry_run_writes_nothing(self):
        self._finished(10, 2, 0)

        call_command('update_elo_ratings', dry_run=True)

        self.assertEqual(EloRating.objects.count(), 0)

    def test_competition_filter(self):
        other_comp = Competition.objects.create(code='PD', name='La Liga', country='Spain')
        Match.objects.create(
            competition=other_comp, season=2024,
            home_team=self.home, away_team=self.away,
            utc_date=self.base - timedelta(days=3),
            status='FINISHED', home_score=2, away_score=0,
        )

        call_command('update_elo_ratings', competitions='PL')

        self.assertEqual(EloRating.objects.filter(competition=other_comp).count(), 0)

    def test_out_of_order_processing_impossible_by_cursor(self):
        """Strict ascending (utc_date, id) ordering means a match dated
        before the cursor is never seen -- chronological integrity is by
        construction, not by luck."""
        later = self._finished(2, 2, 0)
        call_command('update_elo_ratings')

        # A match that somehow arrived with an EARLIER date than the cursor.
        earlier = self._finished(20, 0, 2)
        call_command('update_elo_ratings')

        home = EloRating.objects.get(team=self.home, competition=self.comp, season=None)
        self.assertEqual(home.matches_played, 1)  # earlier match ignored


class CountMarketsTest(SimpleTestCase):
    """Fase 1 (motor de mercados discreto): pure count-distribution math in
    `ml/count_markets.py` -- Poisson/NegBin pmf, over/under, Dixon-Coles
    score matrix, 1X2/BTTS/total-goals from the matrix, and Asian handicap
    (including quarter-line averaging). No DB (mirrors GaussianMarketsTest's
    SimpleTestCase pattern in this same file)."""

    databases = []

    # --- count_pmf_vector ---

    def test_poisson_pmf_sums_to_one_for_mu_sweep(self):
        from predictions.ml.count_markets import count_pmf_vector

        for mu in (0.5, 1.28, 2.88, 9.81, 25.63, 30.0):
            pmf = count_pmf_vector(mu)
            self.assertAlmostEqual(float(pmf.sum()), 1.0, places=9)

    def test_poisson_pmf_mean_matches_mu_for_mu_sweep(self):
        import numpy as np

        from predictions.ml.count_markets import count_pmf_vector

        for mu in (0.5, 1.28, 2.88, 9.81, 25.63, 30.0):
            pmf = count_pmf_vector(mu)
            mean = float(np.sum(np.arange(len(pmf)) * pmf))
            self.assertAlmostEqual(mean, mu, places=6)

    def test_negbin_pmf_sums_to_one_and_variance_matches_formula(self):
        import numpy as np

        from predictions.ml.count_markets import count_pmf_vector

        mu, k = 8.0, 200.0
        pmf = count_pmf_vector(mu, dispersion=k)
        self.assertAlmostEqual(float(pmf.sum()), 1.0, places=9)

        ks = np.arange(len(pmf))
        mean = float(np.sum(ks * pmf))
        var = float(np.sum(((ks - mean) ** 2) * pmf))
        expected_var = mu + mu ** 2 / k
        self.assertAlmostEqual(var, expected_var, places=6)

    def test_negbin_converges_to_poisson_with_huge_dispersion(self):
        from predictions.ml.count_markets import count_pmf_vector

        mu = 4.5
        poisson_pmf = count_pmf_vector(mu)
        negbin_pmf = count_pmf_vector(mu, dispersion=1e9, max_k=len(poisson_pmf) - 1)

        for p, nb in zip(poisson_pmf, negbin_pmf):
            self.assertAlmostEqual(float(p), float(nb), places=7)

    # --- over_under_from_pmf ---

    def test_over_under_from_pmf_sums_to_one_and_push_on_whole_line_only(self):
        from predictions.ml.count_markets import count_pmf_vector, over_under_from_pmf

        pmf = count_pmf_vector(2.7)

        whole = over_under_from_pmf(pmf, 3.0)
        self.assertAlmostEqual(whole['over'] + whole['under'] + whole['push'], 1.0, places=9)
        self.assertGreater(whole['push'], 0.0)

        half = over_under_from_pmf(pmf, 2.5)
        self.assertEqual(half['push'], 0.0)
        self.assertAlmostEqual(half['over'] + half['under'], 1.0, places=9)

    # --- score_matrix / outcome_probabilities ---

    def test_score_matrix_sums_to_one(self):
        from predictions.ml.count_markets import score_matrix

        matrix = score_matrix(1.4, 1.1, rho=-0.1, max_goals=10)
        self.assertAlmostEqual(float(matrix.sum()), 1.0, places=9)

    def test_outcome_probabilities_symmetric_for_equal_lambdas(self):
        from predictions.ml.count_markets import outcome_probabilities, score_matrix

        matrix = score_matrix(1.5, 1.5, rho=-0.1, max_goals=10)
        probs = outcome_probabilities(matrix)

        self.assertAlmostEqual(probs['home'], probs['away'], places=12)
        self.assertAlmostEqual(probs['home'] + probs['draw'] + probs['away'], 1.0, places=9)

    # --- total_pmf ---

    def test_total_pmf_sums_to_one(self):
        from predictions.ml.count_markets import score_matrix, total_pmf

        matrix = score_matrix(1.4, 1.1, rho=-0.1, max_goals=10)
        pmf = total_pmf(matrix)

        self.assertAlmostEqual(float(pmf.sum()), 1.0, places=9)

    # --- btts_probability ---

    def test_btts_probability_matches_inclusion_exclusion_by_hand(self):
        from predictions.ml.count_markets import btts_probability, score_matrix

        matrix = score_matrix(1.4, 1.1, rho=-0.1, max_goals=10)
        row0 = float(matrix[0, :].sum())
        col0 = float(matrix[:, 0].sum())
        expected = 1.0 - row0 - col0 + float(matrix[0, 0])

        self.assertAlmostEqual(btts_probability(matrix), expected, places=9)

    # --- asian_handicap_probabilities ---

    def test_asian_handicap_sums_to_one_for_whole_and_half_lines(self):
        from predictions.ml.count_markets import asian_handicap_probabilities, score_matrix

        matrix = score_matrix(1.4, 1.1, rho=-0.1, max_goals=10)

        for line in (-1.0, 0.0, 0.5, -0.5, 1.0):
            probs = asian_handicap_probabilities(matrix, line)
            self.assertAlmostEqual(probs['home'] + probs['away'] + probs['push'], 1.0, places=9)

    def test_asian_handicap_half_line_has_no_push(self):
        from predictions.ml.count_markets import asian_handicap_probabilities, score_matrix

        matrix = score_matrix(1.4, 1.1, rho=-0.1, max_goals=10)
        probs = asian_handicap_probabilities(matrix, -0.5)

        self.assertEqual(probs['push'], 0.0)
        self.assertAlmostEqual(probs['home'] + probs['away'], 1.0, places=9)

    def test_asian_handicap_push_at_line_zero_equals_draw_probability(self):
        from predictions.ml.count_markets import (
            asian_handicap_probabilities, outcome_probabilities, score_matrix,
        )

        matrix = score_matrix(1.4, 1.1, rho=-0.1, max_goals=10)

        handicap = asian_handicap_probabilities(matrix, 0.0)
        outcomes = outcome_probabilities(matrix)

        self.assertAlmostEqual(handicap['push'], outcomes['draw'], places=9)

    def test_asian_handicap_quarter_line_averages_neighbors(self):
        """Spec: a quarter line (.25/.75) is NOT computed directly from the
        matrix -- it's the average of its two neighboring .0/.5 lines
        (half-stake settlement at each neighbor)."""
        from predictions.ml.count_markets import asian_handicap_probabilities, score_matrix

        matrix = score_matrix(1.4, 1.1, rho=-0.1, max_goals=10)

        neg_quarter = asian_handicap_probabilities(matrix, -0.25)
        neighbor_0 = asian_handicap_probabilities(matrix, 0.0)
        neighbor_neg_half = asian_handicap_probabilities(matrix, -0.5)
        for key in ('home', 'away'):
            expected = (neighbor_0[key] + neighbor_neg_half[key]) / 2.0
            self.assertAlmostEqual(neg_quarter[key], expected, places=9)

        neg_three_quarter = asian_handicap_probabilities(matrix, -0.75)
        neighbor_neg_1 = asian_handicap_probabilities(matrix, -1.0)
        for key in ('home', 'away'):
            expected = (neighbor_neg_half[key] + neighbor_neg_1[key]) / 2.0
            self.assertAlmostEqual(neg_three_quarter[key], expected, places=9)


class TeamMarketRateModelTest(TestCase):
    """Slice A task 1.1 (market-rates-engine): field shape and
    `unique_together` for the new per-team/market/venue rate table. Styled
    on `MarketDistributionParamsModelTest` (tests_ml.py:1037), but keyed by
    team+venue rather than latent (design's mu_home = L_home * att_home[H] *
    def_away[A])."""

    @classmethod
    def setUpTestData(cls):
        cls.competition = Competition.objects.create(
            code='MR', name='Market Rates League', country='Testland'
        )
        cls.team = Team.objects.create(
            api_id=9101, name='Team Rate', short_name='TR', tla='TMR'
        )

    def test_create_with_all_fields(self):
        rate = TeamMarketRate.objects.create(
            team=self.team,
            competition=self.competition,
            season=2024,
            market_key='corners',
            venue='home',
            attack_rate=1.2,
            defense_rate=0.9,
            matches_played=1,
        )

        self.assertEqual(rate.team, self.team)
        self.assertEqual(rate.competition, self.competition)
        self.assertEqual(rate.season, 2024)
        self.assertEqual(rate.market_key, 'corners')
        self.assertEqual(rate.venue, 'home')
        self.assertEqual(rate.attack_rate, 1.2)
        self.assertEqual(rate.defense_rate, 0.9)
        self.assertEqual(rate.matches_played, 1)
        self.assertIsNotNone(rate.calculated_at)
        self.assertIsNotNone(rate.updated_at)

    def test_unique_together_team_competition_season_market_key_venue(self):
        from django.db import IntegrityError

        TeamMarketRate.objects.create(
            team=self.team, competition=self.competition, season=2024,
            market_key='corners', venue='home',
            attack_rate=1.2, defense_rate=0.9, matches_played=1,
        )

        with self.assertRaises(IntegrityError):
            TeamMarketRate.objects.create(
                team=self.team, competition=self.competition, season=2024,
                market_key='corners', venue='home',
                attack_rate=1.5, defense_rate=0.8, matches_played=2,
            )


class MarketRatesFitterTest(SimpleTestCase):
    """Slice B (market-rates-engine): pure IPF fitter in
    `ml/market_rates.py` -- attack/defense rates per team/venue, shrunk
    toward the league average. No DB (mirrors CountMarketsTest/
    GaussianMarketsTest's SimpleTestCase pattern in this same file)."""

    databases = []

    def test_deterministic_fit_same_input_twice_is_byte_identical(self):
        from predictions.ml.market_rates import fit_market_rates

        rows = [
            {'home_team_id': 1, 'away_team_id': 2, 'home_value': 3.0, 'away_value': 1.0},
            {'home_team_id': 2, 'away_team_id': 3, 'home_value': 2.0, 'away_value': 2.0},
            {'home_team_id': 3, 'away_team_id': 1, 'home_value': 1.0, 'away_value': 0.0},
        ]

        first = fit_market_rates(rows, 'goals')
        second = fit_market_rates(rows, 'goals')

        self.assertEqual(first, second)

    def test_single_match_team_shrunk_toward_league_avg_by_exact_factor(self):
        """Spec 'single-match team gets shrunk rate': team 1 (the smallest
        id) is processed first every pass, so on pass 1 every other team's
        parameter is still at its 1.0 default when team 1's attack_home is
        computed -- letting the raw ratio be derived by hand as
        `home_value / league_home_avg`, then compared against the design's
        `(n*p_raw + m) / (n+m)` shrinkage with n=1, m=shrink_m."""
        from predictions.ml.market_rates import fit_market_rates

        rows = [
            {'home_team_id': 1, 'away_team_id': 2, 'home_value': 5.0, 'away_value': 1.0},
            {'home_team_id': 3, 'away_team_id': 4, 'home_value': 1.0, 'away_value': 1.0},
        ]

        result = fit_market_rates(rows, 'goals', passes=1, shrink_m=5.0)

        league_home_avg = (5.0 + 1.0) / 2
        raw = 5.0 / (league_home_avg * 1.0)
        expected_attack = (1 * raw + 5.0) / (1 + 5.0)

        team_1_home = result['teams'][1]['home']
        self.assertEqual(team_1_home['matches'], 1)
        self.assertNotAlmostEqual(team_1_home['attack'], raw, places=6)
        self.assertAlmostEqual(team_1_home['attack'], expected_attack, places=9)

    def test_team_scoring_2x_average_converges_toward_attack_home_2(self):
        """Spec 'synthetic league where one team scores 2x average'."""
        from predictions.ml.market_rates import fit_market_rates

        # A SMALL, repeated set of away opponents (not one-off ids) so each
        # opponent's own defense_away is fitted from many matches and stays
        # near true baseline instead of being shrunk toward the 1.0 default
        # by its own single-match noise -- that noise, not the pool size,
        # is what was capping convergence before this fix.
        opponents = list(range(9000, 9010))
        rows = []
        for i in range(2000):
            home_id = 1000 + i
            away_id = opponents[i % len(opponents)]
            rows.append({
                'home_team_id': home_id, 'away_team_id': away_id,
                'home_value': 2.0, 'away_value': 1.0,
            })

        target_id = 1
        for i in range(60):
            away_id = opponents[i % len(opponents)]
            rows.append({
                'home_team_id': target_id, 'away_team_id': away_id,
                'home_value': 4.0, 'away_value': 1.0,
            })

        result = fit_market_rates(rows, 'goals')

        attack_home_target = result['teams'][target_id]['home']['attack']
        # Ceiling is shrink(2.0, n=60, m=5) = (60*2.0+5)/65 ~= 1.923, not
        # 2.0 -- shrinkage per design D1 is real, not just test noise.
        self.assertAlmostEqual(attack_home_target, 2.0, delta=0.15)

    def test_reproduction_ratio_within_two_percent_on_fitted_set(self):
        """Spec 'reproduction sum(mu)/sum(actual) in [0.98, 1.02]'."""
        from predictions.ml.market_rates import fit_market_rates

        team_ids = list(range(10))
        true_attack = {t: 1.0 + 0.1 * t for t in team_ids}
        true_defense = {t: 1.0 - 0.03 * t for t in team_ids}

        rows = []
        for home in team_ids:
            for away in team_ids:
                if home == away:
                    continue
                home_value = round(2.0 * true_attack[home] * true_defense[away], 2)
                away_value = round(1.0 * true_attack[away] * true_defense[home], 2)
                rows.append({
                    'home_team_id': home, 'away_team_id': away,
                    'home_value': home_value, 'away_value': away_value,
                })

        result = fit_market_rates(rows, 'goals')

        sum_mu = 0.0
        sum_actual = 0.0
        for r in rows:
            teams = result['teams']
            mu_home = (
                result['league_home_avg']
                * teams[r['home_team_id']]['home']['attack']
                * teams[r['away_team_id']]['away']['defense']
            )
            mu_away = (
                result['league_away_avg']
                * teams[r['away_team_id']]['away']['attack']
                * teams[r['home_team_id']]['home']['defense']
            )
            sum_mu += mu_home + mu_away
            sum_actual += r['home_value'] + r['away_value']

        ratio = sum_mu / sum_actual
        self.assertGreaterEqual(ratio, 0.98)
        self.assertLessEqual(ratio, 1.02)

    def test_mirroring_every_fixture_swaps_home_and_away_outputs(self):
        from predictions.ml.market_rates import fit_market_rates

        rows = [
            {'home_team_id': 1, 'away_team_id': 2, 'home_value': 3.0, 'away_value': 1.0},
            {'home_team_id': 2, 'away_team_id': 3, 'home_value': 2.0, 'away_value': 2.0},
            {'home_team_id': 3, 'away_team_id': 1, 'home_value': 1.5, 'away_value': 0.5},
            {'home_team_id': 1, 'away_team_id': 3, 'home_value': 4.0, 'away_value': 1.0},
        ]
        mirrored_rows = [
            {
                'home_team_id': r['away_team_id'], 'away_team_id': r['home_team_id'],
                'home_value': r['away_value'], 'away_value': r['home_value'],
            }
            for r in rows
        ]

        original = fit_market_rates(rows, 'goals')
        mirrored = fit_market_rates(mirrored_rows, 'goals')

        self.assertAlmostEqual(original['league_home_avg'], mirrored['league_away_avg'], places=9)
        self.assertAlmostEqual(original['league_away_avg'], mirrored['league_home_avg'], places=9)

        for team_id, entry in original['teams'].items():
            mirrored_entry = mirrored['teams'][team_id]
            if 'home' in entry:
                self.assertIn('away', mirrored_entry)
                self.assertAlmostEqual(entry['home']['attack'], mirrored_entry['away']['attack'], places=9)
                self.assertAlmostEqual(entry['home']['defense'], mirrored_entry['away']['defense'], places=9)
                self.assertEqual(entry['home']['matches'], mirrored_entry['away']['matches'])
            if 'away' in entry:
                self.assertIn('home', mirrored_entry)
                self.assertAlmostEqual(entry['away']['attack'], mirrored_entry['home']['attack'], places=9)
                self.assertAlmostEqual(entry['away']['defense'], mirrored_entry['home']['defense'], places=9)
                self.assertEqual(entry['away']['matches'], mirrored_entry['home']['matches'])

    def test_empty_rows_yields_zero_averages_and_empty_teams(self):
        from predictions.ml.market_rates import fit_market_rates

        result = fit_market_rates([], 'goals')

        self.assertEqual(result['league_home_avg'], 0.0)
        self.assertEqual(result['league_away_avg'], 0.0)
        self.assertEqual(result['teams'], {})

    def test_venue_with_no_matches_for_a_team_has_no_entry(self):
        from predictions.ml.market_rates import fit_market_rates

        rows = [
            {'home_team_id': 1, 'away_team_id': 2, 'home_value': 3.0, 'away_value': 1.0},
        ]

        result = fit_market_rates(rows, 'goals')

        self.assertIn('home', result['teams'][1])
        self.assertNotIn('away', result['teams'][1])
        self.assertIn('away', result['teams'][2])
        self.assertNotIn('home', result['teams'][2])

    def test_denominator_at_or_below_epsilon_leaves_param_at_default(self):
        """Spec 'denominator <= 1e-9 -> param stays 1.0': `away_value=0`
        for every row makes `league_away_avg == 0`, so the defense_home
        update's denominator (`league_away_avg * attack_away[opponent]`)
        is 0 on every pass -- defense_home must never be touched away
        from its 1.0 default."""
        from predictions.ml.market_rates import fit_market_rates

        rows = [
            {'home_team_id': 1, 'away_team_id': 2, 'home_value': 3.0, 'away_value': 0.0},
        ]

        result = fit_market_rates(rows, 'goals')

        self.assertEqual(result['teams'][1]['home']['defense'], 1.0)


class CalculateMarketRatesCommandTest(TestCase):
    """Slice C1 (market-rates-engine): `calculate_market_rates` management
    command -- args (`--as-of` required, D5), the `utc_date__lt` leak fence
    (D5), no `matches_played` minimum (D6), upsert semantics, `--competition`
    scoping, and per-market non-null gating with `is not None` (D7),
    regression-testing both `enhanced_features.py` defects (truthiness on
    line ~144-158, shared filter on line ~123). Mirrors
    `CalibrateMarketParamsTest` (tests_ml.py:1562) and its `make_match`
    helper."""

    @classmethod
    def setUpTestData(cls):
        cls.competition = Competition.objects.create(
            code='MC', name='Market Rates Command League', country='Testland'
        )
        cls.other_competition = Competition.objects.create(
            code='MC2', name='Other Market Rates League', country='Testland'
        )
        cls.season = 2024
        cls.team_a = Team.objects.create(
            api_id=9301, name='Rates Team A', short_name='RA', tla='RTA'
        )
        cls.team_b = Team.objects.create(
            api_id=9302, name='Rates Team B', short_name='RB', tla='RTB'
        )

    def test_missing_as_of_raises_and_writes_no_rows(self):
        make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 3, 1)), season=self.season,
            home_score=2, away_score=1,
        )

        with self.assertRaises(CommandError):
            call_command(
                'calculate_market_rates', market='goals',
                competition='MC', stdout=StringIO(),
            )

        self.assertEqual(TeamMarketRate.objects.count(), 0)

    def test_same_day_match_excluded_by_as_of_fence(self):
        """D5: `utc_date__lt`, strict -- a match dated exactly on `--as-of`
        must not count."""
        make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 3, 1)), season=self.season,
            home_score=2, away_score=1,
        )

        call_command(
            'calculate_market_rates', market='goals', as_of='2024-03-01',
            competition='MC', stdout=StringIO(),
        )

        self.assertEqual(TeamMarketRate.objects.count(), 0)

    def test_single_qualifying_match_still_writes_row(self):
        """D6: no `matches_played` minimum -- one qualifying match is
        enough to persist a row for that team/market/venue."""
        make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 3, 1)), season=self.season,
            home_score=2, away_score=1,
        )

        call_command(
            'calculate_market_rates', market='goals', as_of='2024-03-02',
            competition='MC', stdout=StringIO(),
        )

        row = TeamMarketRate.objects.get(
            team=self.team_a, competition=self.competition, season=self.season,
            market_key='goals', venue='home',
        )
        self.assertEqual(row.matches_played, 1)

    def test_running_twice_upserts_single_row_with_second_run_values(self):
        make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 3, 1)), season=self.season,
            home_score=2, away_score=1,
        )

        call_command(
            'calculate_market_rates', market='goals', as_of='2024-03-02',
            competition='MC', stdout=StringIO(),
        )
        first_updated_at = TeamMarketRate.objects.get(
            team=self.team_a, competition=self.competition, season=self.season,
            market_key='goals', venue='home',
        ).updated_at

        make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 3, 3)), season=self.season,
            home_score=4, away_score=0,
        )
        call_command(
            'calculate_market_rates', market='goals', as_of='2024-03-04',
            competition='MC', stdout=StringIO(),
        )

        rows = TeamMarketRate.objects.filter(
            team=self.team_a, competition=self.competition, season=self.season,
            market_key='goals', venue='home',
        )
        self.assertEqual(rows.count(), 1)
        row = rows.get()
        self.assertEqual(row.matches_played, 2)
        self.assertGreaterEqual(row.updated_at, first_updated_at)

    def test_competition_scoping_leaves_other_competitions_untouched(self):
        make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 3, 1)), season=self.season,
            home_score=2, away_score=1,
        )
        make_match(
            self.other_competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 3, 1)), season=self.season,
            home_score=3, away_score=0,
        )

        call_command(
            'calculate_market_rates', market='goals', as_of='2024-03-02',
            competition='MC', stdout=StringIO(),
        )

        self.assertTrue(
            TeamMarketRate.objects.filter(competition=self.competition).exists()
        )
        self.assertFalse(
            TeamMarketRate.objects.filter(competition=self.other_competition).exists()
        )

    def test_zero_corners_match_is_counted_not_treated_as_falsy(self):
        """Regression on `enhanced_features.py:144-158`'s truthiness bug:
        `corners_home=0` is a legitimate recorded value, not a missing one,
        and must be counted."""
        make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 3, 1)), season=self.season,
            home_score=1, away_score=0,
            corners_home=0, corners_away=0,
        )

        call_command(
            'calculate_market_rates', market='corners', as_of='2024-03-02',
            competition='MC', stdout=StringIO(),
        )

        row = TeamMarketRate.objects.get(
            team=self.team_a, competition=self.competition, season=self.season,
            market_key='corners', venue='home',
        )
        self.assertEqual(row.matches_played, 1)

    def test_match_with_corners_but_null_shots_only_feeds_corners_market(self):
        """Regression on `enhanced_features.py:123`'s shared-filter bug:
        a match qualifying for the corners market (both corners fields set)
        but with null shots fields must contribute to the corners market's
        rows and must NOT contribute to the shots market's rows."""
        make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 3, 1)), season=self.season,
            home_score=1, away_score=0,
            corners_home=5, corners_away=3,
            shots_home=None, shots_away=None,
        )

        call_command(
            'calculate_market_rates', market='corners', as_of='2024-03-02',
            competition='MC', stdout=StringIO(),
        )
        call_command(
            'calculate_market_rates', market='shots', as_of='2024-03-02',
            competition='MC', stdout=StringIO(),
        )

        self.assertTrue(
            TeamMarketRate.objects.filter(
                team=self.team_a, competition=self.competition, season=self.season,
                market_key='corners', venue='home',
            ).exists()
        )
        self.assertFalse(
            TeamMarketRate.objects.filter(
                team=self.team_a, competition=self.competition, season=self.season,
                market_key='shots', venue='home',
            ).exists()
        )


class CalculateMarketRatesReportTest(TestCase):
    """Slice C2 (market-rates-engine): the per-(competition, season, market)
    verification report `calculate_market_rates` prints after fit/upsert --
    reproduction ratio on the fitted (training) set, holdout MAE vs the
    incumbent baseline evaluated ONLY on matches at/after `--as-of` (D3,
    never the training rows themselves), row counts, and the D4 contract
    that a market losing on MAE still gets its rows written, is flagged
    "not-yet-better", and never makes the command exit non-zero."""

    @classmethod
    def setUpTestData(cls):
        cls.competition = Competition.objects.create(
            code='RPT', name='Report League', country='Testland'
        )
        cls.season = 2024
        cls.team_a = Team.objects.create(
            api_id=9401, name='Report Team A', short_name='RPA', tla='RPA'
        )
        cls.team_b = Team.objects.create(
            api_id=9402, name='Report Team B', short_name='RPB', tla='RPB'
        )

    def test_reproduction_ratio_and_row_count_reported_with_no_holdout_data(self):
        """Basic report shape: reproduction ratio + in-range flag + row
        count for the group, and `n/a (no holdout data)` when nothing
        qualifies at/after `--as-of` -- also proves the training rows
        themselves are never swept into the holdout MAE (if they were,
        this would show a numeric MAE instead of `n/a`)."""
        pairs = [(6, 4), (5, 5), (7, 3), (4, 6)]
        for i, (h_val, a_val) in enumerate(pairs):
            home, away = (self.team_a, self.team_b) if i % 2 == 0 else (self.team_b, self.team_a)
            make_match(
                self.competition, home, away,
                timezone.make_aware(datetime(2024, 1, i + 1)), season=self.season,
                corners_home=h_val, corners_away=a_val,
            )

        out = StringIO()
        call_command(
            'calculate_market_rates', market='corners', as_of='2024-02-01',
            competition='RPT', stdout=out,
        )
        output = out.getvalue()

        self.assertIn('in_range=True', output)
        self.assertIn('rows_written=4', output)
        self.assertIn('holdout_mae: n/a (no holdout data)', output)
        self.assertEqual(
            TeamMarketRate.objects.filter(
                competition=self.competition, season=self.season, market_key='corners',
            ).count(),
            4,
        )

    def test_holdout_mae_prefers_new_engine_when_it_reduces_error(self):
        """New engine's opponent-conditioned fit beats a naive own-average
        incumbent when the holdout opponent's true strength differs sharply
        from the team's training-set opponents."""
        weak_opponents = [
            Team.objects.create(api_id=9410 + i, name=f'Weak Opp {i}', short_name=f'WO{i}', tla=f'WO{i}')
            for i in range(4)
        ]
        strong_opponent_hosts = [
            Team.objects.create(api_id=9420 + i, name=f'Strong Host {i}', short_name=f'SH{i}', tla=f'SH{i}')
            for i in range(4)
        ]
        strong_team = Team.objects.create(
            api_id=9430, name='Strong Defense Team', short_name='SDT', tla='SDT'
        )

        for i, opp in enumerate(weak_opponents):
            make_match(
                self.competition, self.team_a, opp,
                timezone.make_aware(datetime(2024, 1, i + 1)), season=self.season,
                corners_home=8, corners_away=3,
            )
        for i, host in enumerate(strong_opponent_hosts):
            make_match(
                self.competition, host, strong_team,
                timezone.make_aware(datetime(2024, 1, i + 10)), season=self.season,
                corners_home=2, corners_away=3,
            )

        # Holdout: team A hosts the strong-defense team -- exactly on
        # --as-of (proves the `at/after` boundary is inclusive), with a
        # low real corner count consistent with the strong opponent.
        make_match(
            self.competition, self.team_a, strong_team,
            timezone.make_aware(datetime(2024, 4, 1)), season=self.season,
            corners_home=3, corners_away=1,
        )

        out = StringIO()
        call_command(
            'calculate_market_rates', market='corners', as_of='2024-04-01',
            competition='RPT', stdout=out,
        )
        output = out.getvalue()

        self.assertIn('verdict=better', output)

    def test_market_passes_reproduction_but_loses_mae_still_writes_rows_and_flags_not_yet_better(self):
        """D4: a market whose rates pass the reproduction gate but lose on
        MAE still gets its `TeamMarketRate` rows written, is flagged
        `not-yet-better`, and the command still completes (exit code 0 --
        `call_command` raising nothing here IS the zero-exit-code proof)."""
        filler_teams = [
            Team.objects.create(api_id=9440 + i, name=f'Filler {i}', short_name=f'FL{i}', tla=f'F{i}')
            for i in range(20)
        ]
        for i in range(0, len(filler_teams) - 1, 2):
            make_match(
                self.competition, filler_teams[i], filler_teams[i + 1],
                timezone.make_aware(datetime(2024, 1, i + 1)), season=self.season,
                corners_home=5, corners_away=5,
            )
        make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 1, 15)), season=self.season,
            corners_home=9, corners_away=1,
        )

        # Holdout repeats the exact same A-vs-B pattern -- the incumbent's
        # naive own-average nails it (error 0); the shrunk fitted rate
        # (single training match) does not.
        make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 4, 15)), season=self.season,
            corners_home=9, corners_away=1,
        )

        out = StringIO()
        call_command(
            'calculate_market_rates', market='corners', as_of='2024-04-01',
            competition='RPT', stdout=out,
        )
        output = out.getvalue()

        self.assertIn('not-yet-better', output)
        self.assertIn('in_range=True', output)
        self.assertTrue(
            TeamMarketRate.objects.filter(
                team=self.team_a, competition=self.competition, season=self.season,
                market_key='corners', venue='home',
            ).exists()
        )
        self.assertTrue(
            TeamMarketRate.objects.filter(
                team=self.team_b, competition=self.competition, season=self.season,
                market_key='corners', venue='away',
            ).exists()
        )

    def test_sot_market_reports_informational_only_mae_but_shows_reproduction_and_rows(self):
        """No incumbent function exists for `sot` -- the MAE line must say
        so explicitly while reproduction ratio and row count still print
        normally."""
        pairs = [(6, 4), (5, 5), (7, 3), (4, 6)]
        for i, (h_val, a_val) in enumerate(pairs):
            home, away = (self.team_a, self.team_b) if i % 2 == 0 else (self.team_b, self.team_a)
            make_match(
                self.competition, home, away,
                timezone.make_aware(datetime(2024, 1, i + 1)), season=self.season,
                shots_on_target_home=h_val, shots_on_target_away=a_val,
            )
        # A holdout match exists too, to prove the n/a verdict holds even
        # when there IS holdout data -- it's the missing incumbent, not
        # missing data, that forces `n/a`.
        make_match(
            self.competition, self.team_a, self.team_b,
            timezone.make_aware(datetime(2024, 4, 15)), season=self.season,
            shots_on_target_home=5, shots_on_target_away=5,
        )

        out = StringIO()
        call_command(
            'calculate_market_rates', market='sot', as_of='2024-02-01',
            competition='RPT', stdout=out,
        )
        output = out.getvalue()

        self.assertIn('holdout_mae: n/a (informational only, no incumbent for sot)', output)
        self.assertIn('in_range=True', output)
        self.assertIn('rows_written=4', output)

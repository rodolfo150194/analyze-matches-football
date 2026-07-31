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
import tempfile
from datetime import datetime, timedelta

from django.test import SimpleTestCase, TestCase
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

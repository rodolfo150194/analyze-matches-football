"""Tests for the public read-only API foundation (predictions/api/).

Batch A1 scope: only the `/api/` mount point is tested here (empty
DefaultRouter). Batch A2 adds leagues + standings tests. Batch A3 adds
matches list+detail tests. Batch A4 adds team profile tests. Predictions
endpoint is added in batch A5.
"""

from datetime import datetime

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from predictions.models import (
    Competition, Match, MatchIncident, MatchOdds, MatchOddsApiFootball,
    Prediction, Team, TeamStats,
)
from predictions.views import calculate_standings


class ApiRootTests(APITestCase):
    def test_api_root_is_reachable(self):
        response = self.client.get('/api/')
        self.assertEqual(response.status_code, 200)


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

    def test_team_profile_unknown_id_404(self):
        response = self.client.get('/api/teams/999999/')

        self.assertEqual(response.status_code, 404)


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
        self.assertNotIn('Access-Control-Allow-Origin', response)

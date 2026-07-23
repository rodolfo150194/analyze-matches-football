"""Tests for the public read-only API foundation (predictions/api/).

Batch A1 scope: only the `/api/` mount point is tested here (empty
DefaultRouter). Batch A2 adds leagues + standings tests. Batch A3 adds
matches list+detail tests. Teams, predictions endpoints are added in
batches A4-A5.
"""

from datetime import datetime

from django.utils import timezone
from rest_framework.test import APITestCase

from predictions.models import (
    Competition, Match, MatchIncident, MatchOdds, MatchOddsApiFootball,
    Prediction, Team,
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

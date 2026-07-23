"""Tests for the public read-only API foundation (predictions/api/).

Batch A1 scope: only the `/api/` mount point is tested here (empty
DefaultRouter). Batch A2 adds leagues + standings tests. Matches, teams,
predictions endpoints are added in batches A3-A5.
"""

from django.utils import timezone
from rest_framework.test import APITestCase

from predictions.models import Competition, Match, Team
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

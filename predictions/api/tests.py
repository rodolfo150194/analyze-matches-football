"""Tests for the public read-only API foundation (predictions/api/).

Batch A1 scope: only the `/api/` mount point is tested here (empty
DefaultRouter). Endpoint-specific tests (leagues, matches, teams,
predictions) are added in batches A2-A5.
"""

from rest_framework.test import APITestCase


class ApiRootTests(APITestCase):
    def test_api_root_is_reachable(self):
        response = self.client.get('/api/')
        self.assertEqual(response.status_code, 200)

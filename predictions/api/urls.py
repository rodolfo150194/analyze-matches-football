"""URL routing for the public read-only API (predictions/api/).

`DefaultRouter` for `/api/` endpoints. Batch A2 registers `leagues`
(+ standings action). Batch A3 registers `matches`. Batches A4-A5 register
`teams`, `predictions`. Wired into football_django/urls.py under the
`/api/` prefix.
"""

from rest_framework.routers import DefaultRouter

from .views import LeagueViewSet, MatchViewSet

router = DefaultRouter()
router.register('leagues', LeagueViewSet, basename='league')
router.register('matches', MatchViewSet, basename='match')

urlpatterns = router.urls

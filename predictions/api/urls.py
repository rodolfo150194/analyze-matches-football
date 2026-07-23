"""URL routing for the public read-only API (predictions/api/).

`DefaultRouter` for `/api/` endpoints. Batch A2 registers `leagues`
(+ standings action). Batch A3 registers `matches`. Batch A4 registers
`teams`. Batch A5 registers `predictions`. Wired into
football_django/urls.py under the `/api/` prefix.
"""

from rest_framework.routers import DefaultRouter

from .views import LeagueViewSet, MatchViewSet, PredictionViewSet, TeamViewSet

router = DefaultRouter()
router.register('leagues', LeagueViewSet, basename='league')
router.register('matches', MatchViewSet, basename='match')
router.register('teams', TeamViewSet, basename='team')
router.register('predictions', PredictionViewSet, basename='prediction')

urlpatterns = router.urls

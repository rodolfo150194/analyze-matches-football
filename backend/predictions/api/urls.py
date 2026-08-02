"""URL routing for the public read-only API (predictions/api/).

`DefaultRouter` for `/api/` endpoints. Batch A2 registers `leagues`
(+ standings action). Batch A3 registers `matches`. Batch A4 registers
`teams`. Batch A5 registers `predictions`. Batch A7 registers
`value-bets`. Wired into onesitestats/urls.py under the `/api/` prefix.
"""

from rest_framework.routers import DefaultRouter

from .views import (
    LeagueViewSet, MatchViewSet, PredictionViewSet, SyncViewSet, TeamViewSet,
    ValueBetViewSet,
)

router = DefaultRouter()
router.register('leagues', LeagueViewSet, basename='league')
router.register('matches', MatchViewSet, basename='match')
router.register('teams', TeamViewSet, basename='team')
router.register('predictions', PredictionViewSet, basename='prediction')
router.register('sync', SyncViewSet, basename='sync')
router.register('value-bets', ValueBetViewSet, basename='value-bet')

urlpatterns = router.urls

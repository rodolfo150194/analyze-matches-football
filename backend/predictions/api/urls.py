"""URL routing for the public read-only API (predictions/api/).

`DefaultRouter` for `/api/` endpoints. Batch A2 registers `leagues`
(+ standings action). Batch A3 registers `matches`. Batch A4 registers
`teams`. Batch A5 registers `predictions`. Batch A7 registers
`value-bets`. Phase 5 (gaussian-per-market-predictions) registers
`gaussian-predictions`. Wired into onesitestats/urls.py under the `/api/`
prefix.
"""

from rest_framework.routers import DefaultRouter

from .views import (
    GaussianPredictionViewSet, LeagueViewSet, MatchViewSet, PredictionViewSet,
    TeamViewSet, TrendCalibrationViewSet, ValueBetViewSet,
)

router = DefaultRouter()
router.register('leagues', LeagueViewSet, basename='league')
router.register('matches', MatchViewSet, basename='match')
router.register('teams', TeamViewSet, basename='team')
router.register('predictions', PredictionViewSet, basename='prediction')
router.register('value-bets', ValueBetViewSet, basename='value-bet')
router.register('gaussian-predictions', GaussianPredictionViewSet, basename='gaussian-prediction')
router.register('trend-calibration', TrendCalibrationViewSet, basename='trend-calibration')

urlpatterns = router.urls

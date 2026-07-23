"""URL routing for the public read-only API (predictions/api/).

`DefaultRouter` for `/api/` endpoints. Batch A2 registers `leagues`
(+ standings action). Batches A3-A5 register `matches`, `teams`,
`predictions`. Wired into football_django/urls.py under the `/api/`
prefix.
"""

from rest_framework.routers import DefaultRouter

from .views import LeagueViewSet

router = DefaultRouter()
router.register('leagues', LeagueViewSet, basename='league')

urlpatterns = router.urls

"""URL routing for the public read-only API (predictions/api/).

Empty `DefaultRouter` for now — batches A2-A5 register viewsets here
(`leagues`, `matches`, `teams`, `predictions`). Wired into
football_django/urls.py under the `/api/` prefix.
"""

from rest_framework.routers import DefaultRouter

router = DefaultRouter()

urlpatterns = router.urls

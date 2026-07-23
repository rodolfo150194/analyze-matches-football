"""Pagination classes for the public read-only API (predictions/api/)."""

from rest_framework.pagination import PageNumberPagination


class StandardPagination(PageNumberPagination):
    """Default pagination for `/api/` list endpoints.

    page_size=20 per spec (overrides the project-wide REST_FRAMEWORK
    default of 25 defined in settings.py) and allows clients to request a
    different page size via the `page_size` query param.
    """

    page_size = 20
    page_size_query_param = 'page_size'

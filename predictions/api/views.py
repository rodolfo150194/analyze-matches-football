"""Views for the public read-only API (predictions/api/).

Batch A2 adds the leagues ViewSet (+ standings action). Batches A3-A5 add
ReadOnlyModelViewSets for matches, teams and predictions respectively.
"""

from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.viewsets import ReadOnlyModelViewSet

from predictions.models import Competition
from predictions.views import calculate_standings

from .pagination import StandardPagination
from .serializers import CompetitionSerializer, StandingRowSerializer


class LeagueViewSet(ReadOnlyModelViewSet):
    queryset = Competition.objects.order_by('id')
    serializer_class = CompetitionSerializer
    pagination_class = StandardPagination

    @action(detail=True, methods=['get'])
    def standings(self, request, pk=None):
        competition = self.get_object()

        season_param = request.query_params.get('season')
        if season_param is None:
            if competition.current_season is None:
                raise ValidationError({
                    'season': 'This query parameter is required '
                              '(competition has no current_season configured).',
                })
            season = competition.current_season
        else:
            try:
                season = int(season_param)
            except (TypeError, ValueError):
                raise ValidationError({'season': 'Must be an integer.'})

        rows = calculate_standings(competition, season)
        serializer = StandingRowSerializer(rows, many=True)
        return Response(serializer.data)

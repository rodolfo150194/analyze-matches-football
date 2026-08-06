"""Views for the public read-only API (predictions/api/).

Batch A2 adds the leagues ViewSet (+ standings action). Batch A3 adds the
matches ViewSet. Batch A4 adds the (retrieve-only) teams ViewSet. Batch A5
adds the (list-only) predictions ViewSet. Batch A7 adds the (list-only)
value-bets ViewSet.
"""

import logging
import math
import threading
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.management import call_command
from django.db.models import Prefetch
from django.utils import timezone
from rest_framework import filters, mixins, status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet, ReadOnlyModelViewSet

from predictions.ml import gaussian_markets, gaussian_params
from predictions.ml.value_bets import GRADE_TABLE, MARKETS, value_bets_for_matches
from predictions.models import (
    Competition, ImportJob, Match, MatchIncident, PlayerStats, Prediction, Team, TeamStats,
)
from predictions.views import calculate_standings

from .pagination import StandardPagination
from .serializers import (
    CalibrationJobSerializer, CompetitionSerializer, GaussianPredictionSerializer, MatchDetailSerializer,
    MatchListSerializer, PlayerSeasonStatsSerializer, PredictionListSerializer,
    StandingRowSerializer, TeamProfileSerializer, TeamSearchSerializer, TeamStatsSerializer,
    ValueBetSerializer,
)
from .services import (
    TENDENCIAS_DEFAULT_WINDOW,
    TENDENCIAS_VENUES, TENDENCIAS_WINDOWS, compute_trends_for_matches, current_team_stats,
    match_insights, match_player_trends, match_tendencias, team_form,
    team_latest_team_stats, team_player_season_stats, team_xg_trend,
)
from .services import upcoming_fixtures as get_upcoming_fixtures
from .services import recent_fixtures as get_recent_fixtures

_VALUE_BET_GRADES = [grade for _, grade in GRADE_TABLE]

logger = logging.getLogger(__name__)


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

    @action(detail=True, methods=['get'])
    def seasons(self, request, pk=None):
        competition = self.get_object()
        seasons = list(
            Match.objects.filter(competition=competition)
            .values_list('season', flat=True)
            .distinct()
            .order_by('-season')
        )
        return Response(seasons)

    @action(detail=True, methods=['get'])
    def matchdays(self, request, pk=None):
        """All distinct matchdays for a season, unpaginated.

        `/api/matches/` is paginated and ordered by `-utc_date`, so deriving
        matchdays from a page of matches only ever surfaces the most recent
        ones. This action lets clients enumerate every matchday for a
        season without fetching every match.
        """
        competition = self.get_object()

        season_param = request.query_params.get('season')
        if season_param is None:
            raise ValidationError({'season': 'This query parameter is required.'})
        try:
            season = int(season_param)
        except (TypeError, ValueError):
            raise ValidationError({'season': 'Must be an integer.'})

        matchdays = list(
            Match.objects.filter(competition=competition, season=season)
            .exclude(matchday__isnull=True)
            .values_list('matchday', flat=True)
            .distinct()
            .order_by('matchday')
        )
        return Response(matchdays)


class MatchViewSet(ReadOnlyModelViewSet):
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == 'retrieve':
            return MatchDetailSerializer
        return MatchListSerializer

    def get_queryset(self):
        queryset = Match.objects.select_related(
            'competition', 'home_team', 'away_team',
        ).order_by('-utc_date', 'id')

        if self.action == 'retrieve':
            queryset = queryset.select_related(
                'matchodds', 'odds_apifootball',
            ).prefetch_related(
                Prefetch(
                    'incidents',
                    queryset=MatchIncident.objects.select_related(
                        'player', 'team', 'player_in', 'player_out', 'assist_player',
                    ),
                ),
                Prefetch(
                    'predictions',
                    queryset=Prediction.objects.order_by('-created_at'),
                ),
            )

        params = self.request.query_params

        competition = params.get('competition')
        if competition is not None:
            try:
                queryset = queryset.filter(competition_id=int(competition))
            except (TypeError, ValueError):
                raise ValidationError({'competition': 'Must be an integer.'})

        season = params.get('season')
        if season is not None:
            try:
                queryset = queryset.filter(season=int(season))
            except (TypeError, ValueError):
                raise ValidationError({'season': 'Must be an integer.'})

        matchday = params.get('matchday')
        if matchday is not None:
            try:
                queryset = queryset.filter(matchday=int(matchday))
            except (TypeError, ValueError):
                raise ValidationError({'matchday': 'Must be an integer.'})

        status_param = params.get('status')
        if status_param is not None:
            valid_statuses = {choice[0] for choice in Match.STATUS_CHOICES}
            if status_param not in valid_statuses:
                raise ValidationError({
                    'status': f"Must be one of {sorted(valid_statuses)}.",
                })
            queryset = queryset.filter(status=status_param)

        date_param = params.get('date')
        if date_param is not None:
            try:
                parsed_date = datetime.strptime(date_param, '%Y-%m-%d').date()
            except ValueError:
                raise ValidationError({'date': 'Must be in YYYY-MM-DD format.'})

            tz_param = params.get('tz')
            if tz_param is not None:
                # Interpret `date` as a calendar day in the visitor's timezone
                # rather than the UTC day `utc_date__date` would compare
                # against, so matches near local midnight land on the right day.
                try:
                    tzinfo = ZoneInfo(tz_param)
                except (ZoneInfoNotFoundError, ValueError):
                    raise ValidationError({'tz': 'Unknown timezone.'})
                start_local = datetime.combine(parsed_date, time.min, tzinfo)
                end_local = start_local + timedelta(days=1)
                queryset = queryset.filter(utc_date__gte=start_local, utc_date__lt=end_local)
            else:
                queryset = queryset.filter(utc_date__date=parsed_date)

        return queryset

    def retrieve(self, request, *args, **kwargs):
        match_id = kwargs.get('pk')
        logger.info("Fetching match detail id=%s", match_id)
        response = super().retrieve(request, *args, **kwargs)
        logger.info("Match detail id=%s returned status=%s", match_id, response.status_code)
        return response

    @action(detail=False, methods=['get'])
    def trends(self, request):
        """Per-match trend state for a day: `GET /api/matches/trends/?date=&tz=`.

        Reuses `get_queryset`'s own `date`/`tz`/`competition`/... filtering
        so this always matches whatever set of matches `/api/matches/` would
        return for the same query params. `date` is required — without it
        this would compute trends for every match ever imported.
        """
        if request.query_params.get('date') is None:
            raise ValidationError({'date': 'This query parameter is required.'})

        matches = list(self.get_queryset())
        return Response(compute_trends_for_matches(matches))

    @action(detail=True, methods=['get'], url_path='tendencias')
    def tendencias(self, request, pk=None):
        """Per-team match-history breakdown: `GET /api/matches/:id/tendencias/?last=&venue=`.

        See `services.match_tendencias` for the window/venue semantics.
        """
        match = self.get_object()

        last_param = request.query_params.get('last', str(TENDENCIAS_DEFAULT_WINDOW))
        if last_param not in {str(window) for window in TENDENCIAS_WINDOWS}:
            raise ValidationError({'last': f'Must be one of {list(TENDENCIAS_WINDOWS)}.'})
        last = int(last_param)

        venue = request.query_params.get('venue', 'all')
        if venue not in TENDENCIAS_VENUES:
            raise ValidationError({'venue': f'Must be one of {sorted(TENDENCIAS_VENUES)}.'})

        return Response(match_tendencias(match, last=last, venue=venue))

    @action(detail=True, methods=['get'], url_path='player-trends')
    def player_trends(self, request, pk=None):
        """Top-5-per-side player trend ranking: `GET /api/matches/:id/player-trends/?last=`.

        Separate/lazy from `tendencias` (see design D1) -- no `venue` param.
        See `services.match_player_trends` for the eligibility/ranking rules.
        """
        match = self.get_object()

        last_param = request.query_params.get('last', str(TENDENCIAS_DEFAULT_WINDOW))
        if last_param not in {str(window) for window in TENDENCIAS_WINDOWS}:
            raise ValidationError({'last': f'Must be one of {list(TENDENCIAS_WINDOWS)}.'})
        last = int(last_param)

        return Response(match_player_trends(match, last=last))

    @action(detail=True, methods=['get'], url_path='insights')
    def insights(self, request, pk=None):
        """Cross-scope best-market suggestion per category: `GET /api/matches/:id/insights/?last=`.

        See `services.match_insights` for the scope-agreement/confidence rules.
        """
        match = self.get_object()

        last_param = request.query_params.get('last', str(TENDENCIAS_DEFAULT_WINDOW))
        if last_param not in {str(window) for window in TENDENCIAS_WINDOWS}:
            raise ValidationError({'last': f'Must be one of {list(TENDENCIAS_WINDOWS)}.'})
        last = int(last_param)

        return Response(match_insights(match, last=last))


class TeamViewSet(mixins.RetrieveModelMixin, mixins.ListModelMixin, GenericViewSet):
    """Team profile (`GET /api/teams/:id/`) and search (`GET /api/teams/?search=`).

    `list` backs the header's global team search box — `SearchFilter` over
    name/short_name/tla, unpaginated-by-default page size is fine here since
    result sets are small. `retrieve` keeps its richer `TeamProfileSerializer`
    with computed context; `list` uses the lighter `TeamSearchSerializer`.
    """

    queryset = Team.objects.order_by('name')
    filter_backends = [filters.SearchFilter]
    search_fields = ['name', 'short_name', 'tla']
    pagination_class = StandardPagination

    def get_serializer_class(self):
        if self.action == 'list':
            return TeamSearchSerializer
        return TeamProfileSerializer

    def retrieve(self, request, *args, **kwargs):
        team = self.get_object()
        serializer = self.get_serializer(team, context={
            'team_stats': current_team_stats(team),
            'form': team_form(team),
            'xg_trend': team_xg_trend(team),
            'upcoming_fixtures': get_upcoming_fixtures(team, limit=10),
            'recent_fixtures': get_recent_fixtures(team, limit=20),
        })
        return Response(serializer.data)

    @action(detail=True, methods=['get'], url_path='player-stats')
    def player_stats(self, request, pk=None):
        """Season-aggregate player stats for a team's squad: `GET /api/teams/:id/player-stats/?season=`.

        Season resolution mirrors `LeagueViewSet.standings` -- defaults to
        `team.competition.current_season`; when that isn't configured (the
        API-Football sync never populates it) it falls back to the same
        season the team profile resolves (`team_latest_team_stats`), then
        to the team's newest season with player-stats rows. 400s only when
        no season can be resolved at all. Serializer is instantiated
        directly (design D6), not via `get_serializer`, since
        `get_serializer_class` always resolves to `TeamProfileSerializer`
        for non-`list` actions.
        """
        team = self.get_object()

        season_param = request.query_params.get('season')
        if season_param is None:
            current_season = team.competition.current_season if team.competition else None
            if current_season is None:
                # Fall back to the same season the team profile resolves
                # (newest TeamStats row with played matches), then to the
                # team's newest season with player-stats rows --
                # `Competition.current_season` is never populated by the
                # API-Football sync, so a team with real data shouldn't 400.
                # Mirrors Tabla's `current_season ?? seasons[0]` fallback.
                latest = team_latest_team_stats(team)
                current_season = latest.season if latest is not None else None
                if current_season is None:
                    current_season = (
                        PlayerStats.objects.filter(team=team)
                        .order_by('-season')
                        .values_list('season', flat=True)
                        .first()
                    )
            if current_season is None:
                raise ValidationError({
                    'season': 'This query parameter is required '
                              '(team has no competition with current_season configured).',
                })
            season = current_season
        else:
            try:
                season = int(season_param)
            except (TypeError, ValueError):
                raise ValidationError({'season': 'Must be an integer.'})

        rows = team_player_season_stats(team, season)
        serializer = PlayerSeasonStatsSerializer(rows, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['get'], url_path='season-stats')
    def season_stats(self, request, pk=None):
        """Every `TeamStats` row for a team across seasons, newest first:
        `GET /api/teams/:id/season-stats/`. Powers the EquipoPage season
        filter on the season-stats card. Rows with `matches_played == 0`
        (season not started) are skipped, mirroring `team_latest_team_stats`.
        """
        team = self.get_object()
        rows = TeamStats.objects.filter(
            team=team, matches_played__gt=0,
        ).order_by('-season', '-matches_played', '-calculated_at')
        serializer = TeamStatsSerializer(rows, many=True)
        return Response(serializer.data)


class PredictionViewSet(mixins.ListModelMixin, GenericViewSet):
    """Standalone predictions list, `GET /api/predictions/` only.

    List-only (no detail route): the spec's endpoint contract table only
    documents `GET /api/predictions/` for predictions (no
    `GET /api/predictions/:id/`) — same spec-driven narrowing rationale as
    `TeamViewSet` in A4. Uses `ListModelMixin` + `GenericViewSet` (not
    `ReadOnlyModelViewSet`) so the router only exposes the list route.
    """

    serializer_class = PredictionListSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        queryset = Prediction.objects.order_by('-created_at', 'id')

        match_param = self.request.query_params.get('match')
        if match_param is not None:
            try:
                queryset = queryset.filter(match_id=int(match_param))
            except (TypeError, ValueError):
                raise ValidationError({'match': 'Must be an integer.'})

        return queryset


class ValueBetViewSet(GenericViewSet):
    """Ranked value-bet rows, `GET /api/value-bets/` only (no detail route).

    Computed at request time via `value_bets_for_matches` over already
    SCHEDULED matches that have odds attached -- no persistence, no
    caching (design decision #1). Uses an explicit `list()` over a plain
    Python list of rows and `StandardPagination.paginate_queryset(rows)`
    (design decision #7) since ranking is by computed edge, not a DB
    `order_by`.
    """

    serializer_class = ValueBetSerializer
    pagination_class = StandardPagination

    DISCLAIMER = 'unvalidated — no historical backtest yet'

    def get_queryset(self):
        queryset = Match.objects.filter(
            status='SCHEDULED', odds_apifootball__isnull=False,
        ).select_related(
            'competition', 'home_team', 'away_team', 'odds_apifootball',
        ).prefetch_related(
            Prefetch('predictions', queryset=Prediction.objects.order_by('-created_at')),
        )

        params = self.request.query_params

        competition = params.get('competition')
        if competition is not None:
            try:
                queryset = queryset.filter(competition_id=int(competition))
            except (TypeError, ValueError):
                raise ValidationError({'competition': 'Must be an integer.'})

        match_param = params.get('match')
        if match_param is not None:
            try:
                queryset = queryset.filter(id=int(match_param))
            except (TypeError, ValueError):
                raise ValidationError({'match': 'Must be an integer.'})

        date_from = params.get('date_from')
        if date_from is not None:
            try:
                parsed_from = datetime.strptime(date_from, '%Y-%m-%d').date()
            except ValueError:
                raise ValidationError({'date_from': 'Must be in YYYY-MM-DD format.'})
            queryset = queryset.filter(utc_date__date__gte=parsed_from)

        date_to = params.get('date_to')
        if date_to is not None:
            try:
                parsed_to = datetime.strptime(date_to, '%Y-%m-%d').date()
            except ValueError:
                raise ValidationError({'date_to': 'Must be in YYYY-MM-DD format.'})
            queryset = queryset.filter(utc_date__date__lte=parsed_to)

        return queryset

    def list(self, request, *args, **kwargs):
        params = request.query_params

        min_edge = 0.03
        min_edge_param = params.get('min_edge')
        if min_edge_param is not None:
            try:
                min_edge = float(min_edge_param)
            except (TypeError, ValueError):
                raise ValidationError({'min_edge': 'Must be a number.'})

        market_param = params.get('market')
        if market_param is not None and market_param not in MARKETS:
            raise ValidationError({'market': f'Must be one of {sorted(MARKETS)}.'})

        min_grade_param = params.get('min_grade')
        if min_grade_param is not None and min_grade_param not in _VALUE_BET_GRADES:
            raise ValidationError({'min_grade': f'Must be one of {_VALUE_BET_GRADES}.'})

        matches = list(self.get_queryset())
        rows = value_bets_for_matches(matches, min_edge=min_edge)

        if market_param is not None:
            rows = [row for row in rows if row['market'] == market_param]

        if min_grade_param is not None:
            allowed_grades = set(_VALUE_BET_GRADES[:_VALUE_BET_GRADES.index(min_grade_param) + 1])
            rows = [row for row in rows if row['grade'] in allowed_grades]

        page = self.paginate_queryset(rows)
        serializer = self.get_serializer(page, many=True)
        response = self.get_paginated_response(serializer.data)
        response.data['disclaimer'] = self.DISCLAIMER
        return response


class GaussianPredictionViewSet(GenericViewSet):
    """Per-market latent-Gaussian probabilities, `GET /api/gaussian-predictions/`
    only (no detail route). Computed at request time via
    `gaussian_params.params_for_match` (PR3) + `gaussian_markets.*` (PR2) --
    NEVER writes to `Prediction`/`MarketDistributionParams` (design layer 3
    "delivery"; spec's "Read-only computed-at-request-time API"
    requirement). Mirrors `ValueBetViewSet`'s shape: explicit `list()` over
    a plain Python list of computed rows + `StandardPagination.
    paginate_queryset(rows)`.
    """

    serializer_class = GaussianPredictionSerializer
    pagination_class = StandardPagination

    # Default line sets (spec's arbitrary-line scenarios for handicap/O-U
    # goals/corners/shots); the matching `*_line` query param adds one more
    # arbitrary line on top of these, it never replaces the defaults.
    DEFAULT_HANDICAP_LINES = (-1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5)
    DEFAULT_GOALS_LINES = (1.5, 2.5, 3.5)
    DEFAULT_CORNERS_LINES = (8.5, 9.5, 10.5)
    DEFAULT_SHOTS_LINES = (22.5, 24.5)

    def get_queryset(self):
        queryset = Match.objects.select_related('competition', 'home_team', 'away_team')

        params = self.request.query_params

        match_param = params.get('match')
        if match_param is not None:
            try:
                queryset = queryset.filter(id=int(match_param))
            except (TypeError, ValueError):
                raise ValidationError({'match': 'Must be an integer.'})
        else:
            # No explicit match id: bound the scan to scheduled matches, same
            # as ValueBetViewSet (views.py:412-419) -- an unfiltered query
            # over every historical Match would run params_for_match's ~12
            # DB queries per row for the whole table.
            queryset = queryset.filter(status='SCHEDULED')

        competition = params.get('competition')
        if competition is not None:
            try:
                queryset = queryset.filter(competition_id=int(competition))
            except (TypeError, ValueError):
                raise ValidationError({'competition': 'Must be an integer.'})

        date_from = params.get('date_from')
        if date_from is not None:
            try:
                parsed_from = datetime.strptime(date_from, '%Y-%m-%d').date()
            except ValueError:
                raise ValidationError({'date_from': 'Must be in YYYY-MM-DD format.'})
            queryset = queryset.filter(utc_date__date__gte=parsed_from)

        date_to = params.get('date_to')
        if date_to is not None:
            try:
                parsed_to = datetime.strptime(date_to, '%Y-%m-%d').date()
            except ValueError:
                raise ValidationError({'date_to': 'Must be in YYYY-MM-DD format.'})
            queryset = queryset.filter(utc_date__date__lte=parsed_to)

        return queryset

    @staticmethod
    def _optional_line(params, key):
        value = params.get(key)
        if value is None:
            return None
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            raise ValidationError({key: 'Must be a number.'})
        if not math.isfinite(parsed):
            raise ValidationError({key: 'Must be a finite number.'})
        return parsed

    @staticmethod
    def _lines_with_optional(defaults, extra_line):
        lines = list(defaults)
        if extra_line is not None and extra_line not in lines:
            lines.append(extra_line)
        return lines

    @staticmethod
    def _over_under(line, mu, sigma):
        over = gaussian_markets.over_probability(line, mu, sigma)
        return {'over': over, 'under': 1.0 - over}

    def _build_row(self, match, handicap_lines, goals_lines, corners_lines, shots_lines):
        params = gaussian_params.params_for_match(match)
        goal_diff = params['goal_diff']
        goal_total = params['goal_total']
        corners = params['corners_total']
        shots = params['shots_total']
        btts = params['btts']

        return {
            'match': match,
            'markets': {
                '1x2': {
                    'mu': goal_diff['mu'], 'sigma': goal_diff['sigma'],
                    'params_scope': goal_diff['params_scope'],
                    'mu_source': goal_diff['mu_source'], 'sample_size': goal_diff['sample_size'],
                    'probabilities': gaussian_markets.three_way_probabilities(
                        goal_diff['mu'], goal_diff['sigma'],
                    ),
                },
                'handicap': {
                    'mu': goal_diff['mu'], 'sigma': goal_diff['sigma'],
                    'params_scope': goal_diff['params_scope'],
                    'mu_source': goal_diff['mu_source'], 'sample_size': goal_diff['sample_size'],
                    'lines': {
                        line: gaussian_markets.handicap_probabilities(
                            line, goal_diff['mu'], goal_diff['sigma'],
                        )
                        for line in handicap_lines
                    },
                },
                'over_under_goals': {
                    'mu': goal_total['mu'], 'sigma': goal_total['sigma'],
                    'params_scope': goal_total['params_scope'],
                    'mu_source': goal_total['mu_source'], 'sample_size': goal_total['sample_size'],
                    'lines': {
                        line: self._over_under(line, goal_total['mu'], goal_total['sigma'])
                        for line in goals_lines
                    },
                },
                'over_under_corners': {
                    'mu': corners['mu'], 'sigma': corners['sigma'],
                    'params_scope': corners['params_scope'],
                    'mu_source': corners['mu_source'], 'sample_size': corners['sample_size'],
                    'lines': {
                        line: self._over_under(line, corners['mu'], corners['sigma'])
                        for line in corners_lines
                    },
                },
                'over_under_shots': {
                    'mu': shots['mu'], 'sigma': shots['sigma'],
                    'params_scope': shots['params_scope'],
                    'mu_source': shots['mu_source'], 'sample_size': shots['sample_size'],
                    'lines': {
                        line: self._over_under(line, shots['mu'], shots['sigma'])
                        for line in shots_lines
                    },
                },
                'btts': {
                    'probability': gaussian_markets.btts_probability(
                        goal_total['mu'], goal_diff['mu'],
                        goal_total['sigma'], goal_diff['sigma'], goal_diff['rho'],
                    ),
                    'params_scope': btts['params_scope'],
                },
            },
        }

    def list(self, request, *args, **kwargs):
        params = request.query_params

        handicap_lines = self._lines_with_optional(
            self.DEFAULT_HANDICAP_LINES, self._optional_line(params, 'handicap_line'),
        )
        goals_lines = self._lines_with_optional(
            self.DEFAULT_GOALS_LINES, self._optional_line(params, 'goals_line'),
        )
        corners_lines = self._lines_with_optional(
            self.DEFAULT_CORNERS_LINES, self._optional_line(params, 'corners_line'),
        )
        shots_lines = self._lines_with_optional(
            self.DEFAULT_SHOTS_LINES, self._optional_line(params, 'shots_line'),
        )

        # Paginate the queryset BEFORE computing rows: params_for_match runs
        # ~12 DB queries per match, so building rows for the full queryset
        # first (then slicing) would do unbounded work regardless of page
        # size. Page slicing happens at the DB level via LIMIT/OFFSET.
        page = self.paginate_queryset(self.get_queryset())
        matches = page if page is not None else self.get_queryset()
        rows = [
            self._build_row(match, handicap_lines, goals_lines, corners_lines, shots_lines)
            for match in matches
        ]

        if page is not None:
            serializer = self.get_serializer(rows, many=True)
            return self.get_paginated_response(serializer.data)
        serializer = self.get_serializer(rows, many=True)
        return Response(serializer.data)
def run_calibration_worker(job_id):
    """Run the tracked trend-calibration backtest for a job in a background
    thread (trend-calibration-web). Directly mockable in API tests."""
    call_command('run_trend_calibration', job_id=job_id)


class TrendCalibrationViewSet(mixins.RetrieveModelMixin, GenericViewSet):
    """Authenticated trigger + tracker for the trend-calibration backtest.

    `POST /api/trend-calibration/start/` creates an `ImportJob` (params JSON:
    dates, optional competitions/markets, persist flag) and spawns the worker
    thread. `GET /{id}/` polls status/progress/logs; `POST /{id}/cancel/`
    requests a stop before the phase; `GET /latest/` re-attaches a running
    job across page reloads.

    Auth: IsAdminUser (api-permission-hardening) -- `start` accepts a
    `persist` flag that writes the serving table `TrendCalibrationParams`,
    so anonymous/non-staff write access is a production-data hazard. Read
    endpoints (`retrieve`/`latest`) are also admin-gated because the job
    logs/params can leak internal configuration to unauthenticated callers.
    """

    queryset = ImportJob.objects.order_by('-created_at')
    serializer_class = CalibrationJobSerializer
    permission_classes = [IsAdminUser]

    def _active_job_exists(self):
        return ImportJob.objects.filter(
            params__kind='trend_calibration',
            status__in=['pending', 'running'],
        ).exists()

    @action(detail=False, methods=['post'])
    def start(self, request):
        data = request.data
        start_date = data.get('start_date')
        end_date = data.get('end_date')
        if not start_date or not end_date:
            raise ValidationError({
                'start_date': 'Requerido (YYYY-MM-DD).',
                'end_date': 'Requerido (YYYY-MM-DD).',
            })
        for label, value in (('start_date', start_date), ('end_date', end_date)):
            try:
                datetime.strptime(value, '%Y-%m-%d')
            except (TypeError, ValueError):
                raise ValidationError({label: 'Debe ser YYYY-MM-DD.'})

        if self._active_job_exists():
            return Response(
                {'detail': 'Ya hay una calibración en curso.'},
                status=status.HTTP_409_CONFLICT,
            )

        params = {
            'kind': 'trend_calibration',
            'start_date': start_date,
            'end_date': end_date,
        }
        for key in ('competitions', 'markets', 'levels'):
            value = data.get(key)
            if value:
                params[key] = value
        for key in ('threshold', 'min_events', 'min_matches'):
            value = data.get(key)
            if value is not None:
                params[key] = value
        params['persist'] = bool(data.get('persist'))

        job = ImportJob.objects.create(
            created_by=request.user if request.user.is_authenticated else None,
            competitions=params.get('competitions', ''),
            seasons='',
            params=params,
        )
        threading.Thread(target=run_calibration_worker, args=(job.pk,), daemon=True).start()
        return Response(self.get_serializer(job).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        job = self.get_object()
        if job.status in ('pending', 'running'):
            job.cancel_requested = True
            job.save(update_fields=['cancel_requested'])
        return Response(self.get_serializer(job).data)

    @action(detail=False, methods=['get'])
    def latest(self, request):
        """Most recent calibration job, or `{'job': null}` when none exists.

        Returns an envelope (not a bare `null`) so the response always carries
        a JSON Content-Type — a `Response(None)` renders as a body-less reply
        that breaks client parsing.
        """
        job = ImportJob.objects.filter(params__kind='trend_calibration').order_by('-created_at', '-id').first()
        if job is None:
            return Response({'job': None})
        return Response({'job': self.get_serializer(job).data})

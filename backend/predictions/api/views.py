"""Views for the public read-only API (predictions/api/).

Batch A2 adds the leagues ViewSet (+ standings action). Batch A3 adds the
matches ViewSet. Batch A4 adds the (retrieve-only) teams ViewSet. Batch A5
adds the (list-only) predictions ViewSet. Batch A7 adds the (list-only)
value-bets ViewSet.
"""

import logging
import os
import subprocess
import sys
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.db.models import Prefetch
from django.utils import timezone
from rest_framework import filters, mixins, status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet, ReadOnlyModelViewSet

from predictions.ml.value_bets import GRADE_TABLE, MARKETS, value_bets_for_matches
from predictions.models import (
    Competition, ImportJob, Match, MatchIncident, PlayerStats, Prediction, Team, TeamStats,
)
from predictions.views import calculate_standings

from .pagination import StandardPagination
from .serializers import (
    CompetitionSerializer, MatchDetailSerializer, MatchListSerializer,
    PlayerSeasonStatsSerializer, PredictionListSerializer, StandingRowSerializer,
    SyncJobSerializer, TeamProfileSerializer, TeamSearchSerializer, TeamStatsSerializer,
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

# --- Sync jobs (sdd/data-sync-button) -------------------------------------


# Live worker subprocesses keyed by ImportJob pk, so `cancel` can terminate a
# running full sync: a long API-Football phase can't be interrupted from inside
# the same process, but the worker subprocess can be killed.
_SYNC_PROCESSES: dict[int, subprocess.Popen] = {}

# How long a pending/running job may exist without its worker setting
# `started_at` before it is considered dead. `run_full_sync` sets `started_at`
# as its very first action, so a job this old with it still unset provably has
# no live worker (dev-server reload / crash before the subprocess booted) and
# must not 409-block new syncs forever.
_STALE_JOB_GRACE = timedelta(minutes=2)


def _is_stale_active_job(job):
    """True when a pending/running job's worker provably never started.

    `_SYNC_PROCESSES` only reflects the current process: after a dev-server
    reload the dict is wiped while a detached worker may still be running, so a
    missing subprocess alone proves nothing. But a job whose worker never set
    `started_at` within the grace period is provably dead -- and would
    otherwise block all future syncs via the 409 guard forever.
    """
    # Conservative on purpose: a job whose worker DID boot (started_at set) is
    # never reclaimed here, even if its process looks gone -- after a dev-server
    # reload the in-process dict is wiped while the detached worker may still be
    # alive, and without a heartbeat we can't tell "slow" from "dead". Those
    # jobs keep the existing recovery paths (Cancel in the dock, manual fix).
    if job.started_at is not None:
        return False
    proc = _SYNC_PROCESSES.get(job.pk)
    if proc is not None and proc.poll() is None:
        return False
    return (timezone.now() - job.created_at) > _STALE_JOB_GRACE


def _finalize_stale_job(job):
    """Mark a stuck job as `failed` so the 409 guard releases it.

    Mirrors `cancel`: terminal status + completed_at are saved FIRST (a failure
    below must not leave the job active with no live worker, which would
    re-block new syncs), then a best-effort log line.
    """
    job.status = 'failed'
    job.completed_at = timezone.now()
    job.error_message = (
        'El worker de este job no llegó a iniciarse (¿servidor reiniciado o '
        'crash al arrancar?). Se marcó como fallido para desbloquear nuevas '
        'sincronizaciones.'
    )
    job.save(update_fields=['status', 'completed_at', 'error_message'])
    try:
        job.append_log('=== Job reclamado como fallido: el worker nunca inició ===')
    except Exception:
        # Log append is best-effort; the job is already terminal.
        pass


def run_sync_worker(job_id):
    """Run `run_full_sync` for a job in a detached subprocess.

    Mirrors `sync_up_to_date_worker.ps1`, which also shells out to manage.py:
    the flow runs outside the request process, streams progress/logs to the
    ImportJob via LogCapturingStringIO, and can be terminated by `cancel`.
    Module-level so API tests can mock it.
    """
    manage_py = Path(settings.BASE_DIR) / 'manage.py'
    proc = subprocess.Popen(
        [sys.executable, str(manage_py), 'run_full_sync', '--job-id', str(job_id)],
        cwd=str(settings.BASE_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    _SYNC_PROCESSES[job_id] = proc


def _default_sync_seasons():
    """Seasons for a fresh full-sync job (sdd/data-sync-button).

    Mirrors `sync_up_to_date_worker.ps1`: `settings.SYNC_SEASON` may be a
    comma-separated list (e.g. "2025,2026"), and the current year is always
    included when it differs, so the button's "update everything" actually
    covers every season the sync supports -- not just the configured one.
    Falls back to the current year when SYNC_SEASON is unset/invalid.
    """
    now_year = timezone.now().year
    seasons = []
    configured = getattr(settings, 'SYNC_SEASON', None)
    if configured:
        for chunk in str(configured).split(','):
            chunk = chunk.strip()
            try:
                season = int(chunk)
            except (TypeError, ValueError):
                continue
            if season not in seasons:
                seasons.append(season)
    if now_year not in seasons:
        seasons.append(now_year)
    return sorted(seasons)


class SyncViewSet(GenericViewSet):
    """Manual data-sync trigger + job console (sdd/data-sync-button).

    `POST /api/sync/start/` creates an `ImportJob` and spawns a detached
    subprocess running the full flow (`run_full_sync`: sync_scheduled per
    season + complement_sofascore + calculate_stats). `GET /api/sync/{id}/`
    polls progress/logs; `POST /api/sync/{id}/cancel/` terminates the worker
    and finalizes the job. Read-only for clients: jobs are never
    created/mutated directly.
    """
    queryset = ImportJob.objects.all()
    serializer_class = SyncJobSerializer

    @action(detail=False, methods=['post'], url_path='start')
    def start(self, request):
        # Guard against overlapping full syncs (two tabs / double click): the
        # API-Football quota is shared, so only one manual run at a time.
        active = self.queryset.filter(status__in=('pending', 'running')).first()
        if active is not None and not _is_stale_active_job(active):
            return Response(
                self.get_serializer(active).data,
                status=status.HTTP_409_CONFLICT,
            )
        if active is not None:
            # Zombie worker (dev-server reload / crash before it booted): the
            # job would otherwise 409-block new syncs forever. Finalize it as
            # failed and let a fresh job start below.
            _finalize_stale_job(active)

        seasons = _default_sync_seasons()
        job = ImportJob.objects.create(
            competitions='',
            seasons=','.join(str(s) for s in seasons),
        )
        # Drop handles for workers that already exited (Popen is non-blocking).
        for job_id, proc in list(_SYNC_PROCESSES.items()):
            if proc.poll() is not None:
                _SYNC_PROCESSES.pop(job_id, None)
        run_sync_worker(job.pk)
        serializer = self.get_serializer(job)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def retrieve(self, request, pk=None):
        job = self.get_object()
        # Self-heal on poll: a zombie job (worker never started) is finalized
        # here so the dock shows the error and the start button re-enables,
        # instead of "Sincronizando 0%" forever after a server reload.
        if job.status in ('pending', 'running') and _is_stale_active_job(job):
            _finalize_stale_job(job)
            # append_log reloads its own instance; re-read so the response
            # carries the final status AND the reclaim log line.
            job.refresh_from_db()
        serializer = self.get_serializer(job)
        return Response(serializer.data)

    @action(detail=True, methods=['post'], url_path='cancel')
    def cancel(self, request, pk=None):
        job = self.get_object()
        if job.status in ('pending', 'running') and not job.cancel_requested:
            job.cancel_requested = True
            job.save(update_fields=['cancel_requested'])
            # Actually stop the worker NOW: the flag alone is only honored
            # between phases, and a long API-Football phase can't be interrupted
            # from inside the same process -- terminate the subprocess instead.
            proc = _SYNC_PROCESSES.pop(job.pk, None)
            if proc is not None and proc.poll() is None:
                proc.terminate()
            # The subprocess can't run its own cleanup after terminate(), so
            # finalize the job here (keep the progress reached so far). Save
            # the terminal status FIRST: a failure below must not orphan the
            # job as `running` with no live worker (which would block new
            # syncs via the 409 guard forever).
            job.status = 'cancelled'
            job.completed_at = timezone.now()
            job.save(update_fields=['status', 'completed_at'])
            try:
                job.append_log('=== Cancelado por el usuario ===')
            except Exception:
                # Log append is best-effort; the job is already final.
                pass
        serializer = self.get_serializer(job)
        return Response(serializer.data)

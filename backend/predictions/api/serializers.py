"""Serializers for the public read-only API (predictions/api/).

Batch A2 adds serializers for leagues + standings. Batch A3 adds
serializers for matches. Batch A4 adds serializers for teams. Batch A5
adds a serializer for the standalone predictions list. Batch A7 adds a
serializer for the value-bets list.
"""

import json

from django.db.models import F, Q
from rest_framework import serializers

from predictions.api.services import _fixture_context, _result_letter
from predictions.api_football import APIFootball
from predictions.models import (
    Competition, HeadToHead, ImportJob, Match, MatchIncident, MatchInjury, MatchOdds, MatchOddsApiFootball,
    MatchPlayerStats, Player, PlayerStats, Prediction, Team, TeamStats,
)


def orient_head_to_head(row, home_team_id, away_team_id):
    """`HeadToHead` row re-keyed to the current match's home/away perspective.

    `row.team1`/`row.team2` are stored by pk order (`run_headtohead`'s
    convention), not by which side is home in THIS fixture -- `flip` is
    `True` when the home team is stored as `team2`, in which case the
    aggregates (but not the per-meeting rows, which are absolute) need
    swapping. Returns `None` if `row` isn't actually this team pair.
    """
    if {row.team1_id, row.team2_id} != {home_team_id, away_team_id}:
        return None

    flip = row.team1_id != home_team_id

    try:
        entries = json.loads(row.recent_matches or '[]')
    except (TypeError, ValueError):
        entries = []

    recent = []
    for index, entry in enumerate(entries):
        venue = entry.get('team1_venue')
        if venue not in ('H', 'A'):
            continue
        if venue == 'H':
            meeting_home_id, home_score = row.team1_id, entry.get('team1_score')
            meeting_away_id, away_score = row.team2_id, entry.get('team2_score')
        else:
            meeting_home_id, home_score = row.team2_id, entry.get('team2_score')
            meeting_away_id, away_score = row.team1_id, entry.get('team1_score')
        recent.append({
            'key': f'o-{index}',
            'date': entry.get('date'),
            'home_team_id': meeting_home_id,
            'away_team_id': meeting_away_id,
            'home_score': home_score,
            'away_score': away_score,
        })

    return {
        'source': 'official',
        'home_wins': row.team2_wins if flip else row.team1_wins,
        'draws': row.draws,
        'away_wins': row.team1_wins if flip else row.team2_wins,
        'total': row.total_matches,
        'home_goals': row.team2_goals if flip else row.team1_goals,
        'away_goals': row.team1_goals if flip else row.team2_goals,
        'recent': recent,
    }


class CompetitionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Competition
        fields = [
            'id', 'name', 'code', 'country', 'country_code',
            'country_flag', 'logo_url', 'current_season',
        ]


class StandingTeamSerializer(serializers.ModelSerializer):
    class Meta:
        model = Team
        fields = ['name', 'short_name', 'tla', 'crest_url']


class StandingRowSerializer(serializers.Serializer):
    """Adapts a single row of `calculate_standings()`'s return list.

    `calculate_standings()` (predictions/views.py) returns plain dicts with
    a nested Team model instance under `team` and an optional nested dict
    under `team_stats` — this serializer wraps that shape as-is, it does
    not reimplement the calculation.
    """

    position = serializers.IntegerField()
    team_id = serializers.IntegerField()
    team = StandingTeamSerializer()
    played = serializers.IntegerField()
    won = serializers.IntegerField()
    drawn = serializers.IntegerField()
    lost = serializers.IntegerField()
    goals_for = serializers.IntegerField()
    goals_against = serializers.IntegerField()
    goal_difference = serializers.IntegerField()
    points = serializers.IntegerField()
    team_stats = serializers.JSONField(allow_null=True)


class TeamMiniSerializer(serializers.ModelSerializer):
    """Minimal Team representation, nested inside match list/detail."""

    class Meta:
        model = Team
        fields = ['id', 'name', 'tla', 'crest_url']


class TeamSearchSerializer(serializers.ModelSerializer):
    """Team row for `GET /api/teams/?search=`, the header search box."""

    class Meta:
        model = Team
        fields = ['id', 'name', 'short_name', 'tla', 'crest_url', 'competition_id']


class MatchIncidentSerializer(serializers.ModelSerializer):
    """A single `MatchIncident`, as an item in a match's incident timeline."""

    team_id = serializers.PrimaryKeyRelatedField(source='team', read_only=True)
    player_name = serializers.SerializerMethodField()
    player_in_name = serializers.SerializerMethodField()
    player_out_name = serializers.SerializerMethodField()
    assist_player_name = serializers.SerializerMethodField()

    class Meta:
        model = MatchIncident
        fields = [
            'id', 'incident_type', 'time', 'time_added', 'is_home',
            'team_id', 'player_name', 'player_in_name', 'player_out_name',
            'assist_player_name', 'description', 'score_home', 'score_away',
        ]

    def get_player_name(self, obj):
        return obj.player.name if obj.player else None

    def get_player_in_name(self, obj):
        return obj.player_in.name if obj.player_in else None

    def get_player_out_name(self, obj):
        return obj.player_out.name if obj.player_out else None

    def get_assist_player_name(self, obj):
        return obj.assist_player.name if obj.assist_player else None


class PredictionSerializer(serializers.ModelSerializer):
    """A single `Prediction`, embedded in a match's detail response."""

    class Meta:
        model = Prediction
        fields = [
            'prob_home', 'prob_draw', 'prob_away',
            'prob_over_25', 'prob_btts', 'model_version', 'created_at',
        ]


class PredictionListSerializer(PredictionSerializer):
    """Full `Prediction` representation for `GET /api/predictions/`.

    Extends the embedded `PredictionSerializer` (added in A3) with
    `match_id`, so a standalone prediction row can be tied back to its
    match — absent from the embedded version since that one is already
    nested inside a match's own detail response.

    `stale_prediction` FLAGS a row whose match has already kicked off or
    finished (prediction-pipeline-automation, change C): with `predict`
    not yet automated, `/api/predictions/` can serve arbitrarily old rows
    and nothing told the consumer. Mirrors value_bets' `stale_odds` -- it
    flags, it does not hide.
    """

    match_id = serializers.IntegerField(read_only=True)
    stale_prediction = serializers.SerializerMethodField()

    class Meta(PredictionSerializer.Meta):
        fields = PredictionSerializer.Meta.fields + ['match_id', 'stale_prediction']

    def get_stale_prediction(self, obj):
        # A prediction is stale once its match is no longer SCHEDULED (the
        # prediction can no longer be acted on). Null utc_date/status never
        # occur in practice, but be safe rather than wrong.
        match = getattr(obj, 'match', None)
        if match is None or not match.utc_date or match.status != 'SCHEDULED':
            return True
        return False


class MatchListSerializer(serializers.ModelSerializer):
    """Lightweight `Match` representation for `GET /api/matches/`."""

    competition_id = serializers.IntegerField(read_only=True)
    home_team = TeamMiniSerializer(read_only=True)
    away_team = TeamMiniSerializer(read_only=True)
    result = serializers.ReadOnlyField()

    class Meta:
        model = Match
        fields = [
            'id', 'competition_id', 'season', 'matchday',
            'home_team', 'away_team', 'utc_date', 'status',
            'home_score', 'away_score', 'result',
        ]


class TeamFixtureSerializer(MatchListSerializer):
    """Recent finished match for a team profile: adds the team's own result
    letter ('W'/'D'/'L') and a home flag, so the frontend can render
    result rows without re-deriving perspective client-side.
    """

    team_result = serializers.SerializerMethodField()
    is_home = serializers.SerializerMethodField()

    class Meta(MatchListSerializer.Meta):
        fields = MatchListSerializer.Meta.fields + ['team_result', 'is_home']

    def get_team_result(self, obj):
        return _result_letter(obj, self.context['team_id'])

    def get_is_home(self, obj):
        return obj.home_team_id == self.context['team_id']


class MatchOddsSerializer(serializers.ModelSerializer):
    class Meta:
        model = MatchOdds
        exclude = ['id', 'match']


class MatchOddsApiFootballSerializer(serializers.ModelSerializer):
    class Meta:
        model = MatchOddsApiFootball
        exclude = ['id', 'match']


class MatchDetailSerializer(serializers.ModelSerializer):
    """Rich `Match` representation for `GET /api/matches/:id/`.

    Odds branch by status (SCHEDULED -> MatchOddsApiFootball, else ->
    MatchOdds), per design decision — both models expose the same
    `fair_probs_1x2` property, so the math itself is never reimplemented
    here, only the choice of which odds row to read from.
    """

    competition_id = serializers.IntegerField(read_only=True)
    home_team = TeamMiniSerializer(read_only=True)
    away_team = TeamMiniSerializer(read_only=True)
    result = serializers.ReadOnlyField()
    total_goals = serializers.ReadOnlyField()
    both_teams_scored = serializers.ReadOnlyField()
    xg_total = serializers.ReadOnlyField()
    xg_difference = serializers.ReadOnlyField()
    incidents = MatchIncidentSerializer(many=True, read_only=True)
    odds = serializers.SerializerMethodField()
    prediction = serializers.SerializerMethodField()
    stats = serializers.SerializerMethodField()
    bookmaker_odds = serializers.SerializerMethodField()
    advanced_data = serializers.SerializerMethodField()
    half_time = serializers.SerializerMethodField()
    head_to_head = serializers.SerializerMethodField()
    player_stats = serializers.SerializerMethodField()
    fixture_context = serializers.SerializerMethodField()
    injuries = serializers.SerializerMethodField()

    class Meta:
        model = Match
        fields = [
            'id', 'competition_id', 'season', 'matchday',
            'home_team', 'away_team', 'utc_date', 'status',
            'home_score', 'away_score',
            'result', 'total_goals', 'both_teams_scored', 'xg_total', 'xg_difference',
            'incidents', 'odds', 'prediction',
            'venue', 'referee', 'attendance', 'stats', 'bookmaker_odds', 'advanced_data',
            'half_time', 'head_to_head', 'player_stats', 'fixture_context', 'injuries',
        ]

    def get_odds(self, obj):
        odds_obj = (
            getattr(obj, 'odds_apifootball', None) if obj.status == 'SCHEDULED'
            else getattr(obj, 'matchodds', None)
        )
        if odds_obj is None:
            return None
        return odds_obj.fair_probs_1x2

    def get_prediction(self, obj):
        predictions = list(obj.predictions.all())
        if not predictions:
            return None
        return PredictionSerializer(predictions[0]).data

    def get_stats(self, obj):
        return {
            "possession": {"home": obj.possession_home, "away": obj.possession_away},
            "shots": {"home": obj.shots_home, "away": obj.shots_away},
            "shots_on_target": {"home": obj.shots_on_target_home, "away": obj.shots_on_target_away},
            "shots_off_target": {"home": obj.shots_off_target_home, "away": obj.shots_off_target_away},
            "shots_blocked": {"home": obj.shots_blocked_home, "away": obj.shots_blocked_away},
            "corners": {"home": obj.corners_home, "away": obj.corners_away},
            "fouls": {"home": obj.fouls_home, "away": obj.fouls_away},
            "offsides": {"home": obj.offsides_home, "away": obj.offsides_away},
            "yellow_cards": {"home": obj.yellow_cards_home, "away": obj.yellow_cards_away},
            "red_cards": {"home": obj.red_cards_home, "away": obj.red_cards_away},
            "hit_woodwork": {"home": obj.hit_woodwork_home, "away": obj.hit_woodwork_away},
            "free_kicks_conceded": {"home": obj.free_kicks_conceded_home, "away": obj.free_kicks_conceded_away},
            "booking_points": {"home": obj.booking_points_home, "away": obj.booking_points_away},
            "xg": {"home": obj.xg_home, "away": obj.xg_away},
        }

    def get_bookmaker_odds(self, obj):
        odds_obj = (
            getattr(obj, 'odds_apifootball', None) if obj.status == 'SCHEDULED'
            else getattr(obj, 'matchodds', None)
        )
        if odds_obj is None:
            return None
        if obj.status == 'SCHEDULED':
            return {'source': 'api_football', **MatchOddsApiFootballSerializer(odds_obj).data}
        return {'source': 'football_data', **MatchOddsSerializer(odds_obj).data}

    def get_advanced_data(self, obj):
        return {
            'momentum_graph': obj.momentum_graph,
            'shotmap_data': obj.shotmap_data,
            'best_players': obj.best_players,
            'events_data': obj.events_data,
            'lineups_data': obj.lineups_data,
            'players_data': obj.players_data,
            'injuries_data': obj.injuries_data,
            'odds_data': obj.odds_data,
            'lineups': self._get_lineups_by_side(obj),
        }

    def _get_lineups_by_side(self, obj):
        """Splits Match.lineups_data (flat, both teams) into home/away for
        the frontend -- team_api_id is dropped since it's redundant once
        split and shouldn't leak past the serializer boundary."""
        if not obj.lineups_data:
            return None
        rows = APIFootball.parse_lineups(obj.lineups_data)
        home, away = [], []
        for row in rows:
            side = home if row['team_api_id'] == obj.home_team.api_id else away
            side.append({k: v for k, v in row.items() if k != 'team_api_id'})
        return {'home': home, 'away': away}

    def get_half_time(self, obj):
        if obj.home_score_ht is None or obj.away_score_ht is None:
            return None
        second_half = None
        if obj.home_score is not None and obj.away_score is not None:
            second_half = {
                'home': obj.home_score - obj.home_score_ht,
                'away': obj.away_score - obj.away_score_ht,
            }
        return {
            'home_score_ht': obj.home_score_ht,
            'away_score_ht': obj.away_score_ht,
            'second_half': second_half,
        }

    def get_head_to_head(self, obj):
        """Official `HeadToHead` row (`source: 'official'`) when one exists
        for this team pair, else the existing computed-from-`Match` fallback
        (`source: 'computed'`) -- the two sources are never merged.

        `HeadToHead` is synced by `run_headtohead` (sync_apifootball.py),
        which fetches each pair's COMPLETE direct-encounter history from
        API-Football, independent of how many seasons this DB has locally
        imported -- see `orient_head_to_head()` for why the row's
        `team1`/`team2` need re-keying to this match's home/away.
        """
        row = HeadToHead.objects.filter(
            Q(team1_id=obj.home_team_id, team2_id=obj.away_team_id)
            | Q(team1_id=obj.away_team_id, team2_id=obj.home_team_id),
        ).first()
        if row is not None:
            oriented = orient_head_to_head(row, obj.home_team_id, obj.away_team_id)
            if oriented is not None:
                return oriented

        prior_meetings = Match.objects.filter(
            Q(home_team=obj.home_team, away_team=obj.away_team)
            | Q(home_team=obj.away_team, away_team=obj.home_team),
            status='FINISHED',
        ).exclude(pk=obj.pk).select_related('home_team', 'away_team').order_by('-utc_date')

        home_wins = draws = away_wins = 0
        recent = []
        for meeting in prior_meetings[:10]:
            if meeting.home_score == meeting.away_score:
                draws += 1
                winner_team_id = None
            elif meeting.home_score > meeting.away_score:
                winner_team_id = meeting.home_team_id
            else:
                winner_team_id = meeting.away_team_id

            if winner_team_id == obj.home_team_id:
                home_wins += 1
            elif winner_team_id == obj.away_team_id:
                away_wins += 1

            recent.append({
                'key': f'm-{meeting.id}',
                'date': meeting.utc_date,
                'home_team_id': meeting.home_team_id,
                'away_team_id': meeting.away_team_id,
                'home_score': meeting.home_score,
                'away_score': meeting.away_score,
            })

        return {
            'source': 'computed',
            'home_wins': home_wins,
            'draws': draws,
            'away_wins': away_wins,
            'total': home_wins + draws + away_wins,
            'home_goals': None,
            'away_goals': None,
            'recent': recent,
        }

    def get_fixture_context(self, obj):
        """H2H-adjacent rest-days/rotation-risk/stakes panel, SCHEDULED only.

        Only meaningful pre-kickoff (design D2) — same status-branch shape as
        `get_odds`/`get_bookmaker_odds` above, kept as a field on this
        serializer rather than its own endpoint to avoid a 4th round trip for
        a small H2H-adjacent panel.
        """
        if obj.status != 'SCHEDULED':
            return None
        return _fixture_context(obj)

    def get_player_stats(self, obj):
        performances = MatchPlayerStats.objects.filter(match=obj).select_related(
            'player',
        ).order_by('-started', '-rating')

        home, away = [], []
        for performance in performances:
            row = {
                'player_id': performance.player_id,
                'name': performance.player.name,
                'position': performance.position,
                'started': performance.started,
                'substitute': performance.substitute,
                'minutes_played': performance.minutes_played,
                'rating': performance.rating,
                'goals': performance.goals,
                'assists': performance.assists,
                'xg': performance.xg,
                'xa': performance.xa,
                'shots': performance.shots,
                'key_passes': performance.key_passes,
                'tackles': performance.tackles,
                'shirt_number': performance.shirt_number,
                'yellow_card': performance.yellow_card,
                'red_card': performance.red_card,
                'shots_on_target': performance.shots_on_target,
                'passes_attempted': performance.passes_attempted,
                'interceptions': performance.interceptions,
                'blocked_shots': performance.blocked_shots,
                'duels_won': performance.duels_won,
                'duels_lost': performance.duels_lost,
                'dribbles_successful': performance.dribbles_successful,
                'dribbles_attempted': performance.dribbles_attempted,
                'was_fouled': performance.was_fouled,
                'fouls_committed': performance.fouls_committed,
                'offsides': performance.offsides,
            }
            if performance.position == 'G':
                row['saves'] = performance.saves
            if performance.team_id == obj.home_team_id:
                home.append(row)
            else:
                away.append(row)

        return {'home': home, 'away': away}

    def get_injuries(self, obj):
        """Pre-kickoff absences, SCHEDULED only (design D5).

        `synced_at` is what lets the UI distinguish "never fetched" from
        "fetched, nobody out" — an empty-but-non-null result is a real
        signal, not the absence of one.
        """
        if obj.status != 'SCHEDULED':
            return None
        rows = MatchInjury.objects.filter(match=obj).select_related('player').order_by('player_name')
        home, away = [], []
        for row in rows:
            bucket = (
                home if row.team_id == obj.home_team_id
                else away if row.team_id == obj.away_team_id
                else None
            )
            if bucket is None:
                continue
            bucket.append({
                'player_id': row.player_id,
                'player_name': row.player_name,
                'injury_type': row.injury_type,
                'reason': row.reason,
            })
        return {'synced_at': obj.injuries_synced_at, 'home': home, 'away': away}


class TeamStatsSerializer(serializers.ModelSerializer):
    """Full latest-season `TeamStats` row, nested in a team profile."""

    points = serializers.ReadOnlyField()
    goal_difference = serializers.ReadOnlyField()

    class Meta:
        model = TeamStats
        exclude = ['id', 'team', 'competition']


class PlayerMiniSerializer(serializers.ModelSerializer):
    """Squad-list row, nested in a team profile."""

    class Meta:
        model = Player
        fields = ['id', 'name', 'short_name', 'position', 'photo']


class PlayerSeasonStatsSerializer(serializers.ModelSerializer):
    """One season-aggregate `PlayerStats` row, for `TeamViewSet.player_stats`.

    Explicit `Meta.fields` allowlist (design D1), not `Meta.exclude` — the
    sync writer (`sync_apifootball.py`) only ever populates these 26 stat
    fields; an allowlist can't silently expose a future model field the way
    `exclude` would. `saves`/`goals_conceded`/`pens_saved` pass through as
    `None` for outfield players rather than being coerced to `0`.
    """

    player = PlayerMiniSerializer(read_only=True)

    class Meta:
        model = PlayerStats
        fields = [
            'id', 'season', 'player',
            'matches_played', 'minutes_played', 'starts',
            'goals', 'assists', 'penalties_scored', 'penalties_attempted',
            'shots_total', 'shots_on_target', 'shot_accuracy_pct',
            'passes_attempted', 'key_passes', 'pass_completion_pct',
            'tackles', 'interceptions', 'blocks',
            'dribbles_attempted', 'dribbles_completed', 'dribble_success_pct',
            'fouls_committed', 'fouls_drawn', 'yellow_cards', 'red_cards',
            'saves', 'goals_conceded', 'pens_saved',
        ]


class TeamProfileSerializer(serializers.ModelSerializer):
    """`Team` detail for `GET /api/teams/:id/`.

    `team_stats`/`form`/`xg_trend`/`upcoming_fixtures` are computed in
    `predictions/api/services.py` and injected via serializer `context`
    by `TeamViewSet.retrieve`, rather than recomputed here — keeps this
    serializer thin/testable per design. `squad` is a plain FK reverse
    relation (`Player.team`), no computation needed, so it reads directly
    off `obj` instead of going through that context/services indirection.
    """

    team_stats = serializers.SerializerMethodField()
    form = serializers.SerializerMethodField()
    xg_trend = serializers.SerializerMethodField()
    upcoming_fixtures = serializers.SerializerMethodField()
    recent_fixtures = serializers.SerializerMethodField()
    squad = serializers.SerializerMethodField()
    venue = serializers.SerializerMethodField()
    coach = serializers.SerializerMethodField()
    competition = serializers.SerializerMethodField()

    class Meta:
        model = Team
        fields = [
            'id', 'name', 'short_name', 'tla', 'crest_url',
            'team_stats', 'competition', 'form', 'xg_trend',
            'upcoming_fixtures', 'recent_fixtures', 'squad', 'venue', 'coach',
        ]

    def get_team_stats(self, obj):
        stats = self.context.get('team_stats')
        return TeamStatsSerializer(stats).data if stats is not None else None

    def get_competition(self, obj):
        """Competition of the team's latest `TeamStats` row, so the frontend
        can link the team profile to its standings (`/leagues/:id/standings/`).
        `None` when the team has no stats row. Mirrors the fallback in
        `team_latest_team_stats` -- the row that also decides the season.
        """
        stats = self.context.get('team_stats')
        if stats is None or stats.competition_id is None:
            return None
        return CompetitionMiniSerializer(stats.competition).data

    def get_form(self, obj):
        return self.context.get('form', '')

    def get_xg_trend(self, obj):
        return self.context.get('xg_trend', [])

    def get_squad(self, obj):
        players = obj.players.order_by('position', 'name')
        return PlayerMiniSerializer(players, many=True).data

    def get_upcoming_fixtures(self, obj):
        fixtures = self.context.get('upcoming_fixtures', [])
        return MatchListSerializer(fixtures, many=True).data
    def get_recent_fixtures(self, obj):
        fixtures = self.context.get('recent_fixtures', [])
        return TeamFixtureSerializer(
            fixtures, many=True, context={'team_id': obj.id},
        ).data


    def get_venue(self, obj):
        """Home-venue block; None until the venue sync populates a name."""
        if not obj.venue_name:
            return None
        return {
            'name': obj.venue_name,
            'city': obj.venue_city or None,
            'capacity': obj.venue_capacity,
            'surface': obj.venue_surface or None,
            'image': obj.venue_image or None,
        }

    def get_coach(self, obj):
        """Current coach; `None` when the team has no `Coach` row.

        A team can have more than one `Coach` row (`_upsert_coach` keys on
        `api_id`), so the pick must be deterministic: newest
        `tenure_start_date` wins, with rows missing a date sorted last.
        """
        coach = obj.coaches.order_by(
            F('tenure_start_date').desc(nulls_last=True), '-synced_at', '-api_id',
        ).first()
        if coach is None:
            return None
        return {
            'name': coach.name,
            'photo': coach.photo or None,
            'nationality': coach.nationality or None,
            'tenure_start_date': coach.tenure_start_date,
        }


class CompetitionMiniSerializer(serializers.ModelSerializer):
    """Minimal Competition representation, nested inside a value-bet row."""

    class Meta:
        model = Competition
        fields = ['id', 'name', 'code']


class ValueBetMatchSerializer(serializers.ModelSerializer):
    """Minimal match context nested inside each `ValueBetSerializer` row."""

    home_team = TeamMiniSerializer(read_only=True)
    away_team = TeamMiniSerializer(read_only=True)
    competition = CompetitionMiniSerializer(read_only=True)

    class Meta:
        model = Match
        fields = ['id', 'utc_date', 'home_team', 'away_team', 'competition']


class ValueBetSerializer(serializers.Serializer):
    """Adapts one row dict from `value_bets_for_matches()`
    (predictions/ml/value_bets.py) -- plain `Serializer`, same precedent as
    `StandingRowSerializer` for computed (non-ORM) rows.
    """

    match = ValueBetMatchSerializer()
    market = serializers.CharField()
    selection = serializers.CharField()
    selection_label = serializers.CharField()
    model_prob = serializers.FloatField()
    fair_prob = serializers.FloatField()
    edge = serializers.FloatField()
    odds = serializers.FloatField()
    bookmaker = serializers.CharField(allow_null=True)
    devig = serializers.CharField()
    grade = serializers.CharField()
    kelly_fraction = serializers.FloatField()
    stake_pct = serializers.FloatField()
    ev_per_unit = serializers.FloatField()
    overround_pct = serializers.FloatField()
    odds_fetched_at = serializers.DateTimeField()
    risk_flags = serializers.ListField(child=serializers.CharField())
    # Additive, nullable (design D7): null for 1x2/over_under_25 (no line);
    # corners populates both -- model_line is the graded line (9.5/10.5),
    # line is the bookmaker's actual offered line when it differs.
    line = serializers.FloatField(allow_null=True)
    model_line = serializers.FloatField(allow_null=True)


class GaussianMarketSerializer(serializers.Serializer):
    """One entry of `GaussianPredictionSerializer.markets` (Phase 5,
    gaussian-per-market-predictions). Shape differs per market key -- 1x2
    carries `probabilities`, handicap/over-under carry `lines`, btts carries
    only `probability` -- so every field is optional; the view only ever
    populates the fields relevant to the market it is building.
    """

    mu = serializers.FloatField(required=False)
    sigma = serializers.FloatField(required=False)
    params_scope = serializers.CharField(required=False)
    mu_source = serializers.CharField(required=False)
    sample_size = serializers.IntegerField(required=False, allow_null=True)
    probabilities = serializers.DictField(required=False)
    lines = serializers.DictField(required=False)
    probability = serializers.FloatField(required=False)


class GaussianPredictionSerializer(serializers.Serializer):
    """Adapts one row dict built by `GaussianPredictionViewSet.list()` --
    plain `Serializer` over a computed (non-ORM) dict, same precedent as
    `ValueBetSerializer` above. Never backed by a persisted model instance
    (spec: "Read-only computed-at-request-time API").
    """

    match = ValueBetMatchSerializer()
    markets = serializers.DictField(child=GaussianMarketSerializer())
class CalibrationJobSerializer(serializers.ModelSerializer):
    """Read-only view of an `ImportJob` used as a tracked trend-calibration job
    (trend-calibration-web): status, progress, cancel flag, error, logs and the
    JSON `params` that carry the backtest arguments."""

    class Meta:
        model = ImportJob
        fields = [
            'id', 'status', 'created_at', 'started_at', 'completed_at',
            'competitions', 'seasons', 'params', 'progress_percentage',
            'current_step', 'cancel_requested', 'error_message', 'logs',
            'result_counts',
        ]
        read_only_fields = fields

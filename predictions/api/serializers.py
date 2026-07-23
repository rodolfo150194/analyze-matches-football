"""Serializers for the public read-only API (predictions/api/).

Batch A2 adds serializers for leagues + standings. Batch A3 adds
serializers for matches. Batches A4-A5 add serializers for teams and
predictions respectively.
"""

from rest_framework import serializers

from predictions.models import Competition, Match, MatchIncident, Prediction, Team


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


class MatchIncidentSerializer(serializers.ModelSerializer):
    """A single `MatchIncident`, as an item in a match's incident timeline."""

    team_id = serializers.PrimaryKeyRelatedField(source='team', read_only=True)
    player_name = serializers.SerializerMethodField()

    class Meta:
        model = MatchIncident
        fields = [
            'id', 'incident_type', 'time', 'time_added', 'is_home',
            'team_id', 'player_name', 'description', 'score_home', 'score_away',
        ]

    def get_player_name(self, obj):
        return obj.player.name if obj.player else None


class PredictionSerializer(serializers.ModelSerializer):
    """A single `Prediction`, embedded in a match's detail response."""

    class Meta:
        model = Prediction
        fields = [
            'prob_home', 'prob_draw', 'prob_away',
            'prob_over_25', 'prob_btts', 'model_version', 'created_at',
        ]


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

    class Meta:
        model = Match
        fields = [
            'id', 'competition_id', 'season', 'matchday',
            'home_team', 'away_team', 'utc_date', 'status',
            'home_score', 'away_score',
            'result', 'total_goals', 'both_teams_scored', 'xg_total', 'xg_difference',
            'incidents', 'odds', 'prediction',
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
        prediction = obj.predictions.order_by('-created_at').first()
        if prediction is None:
            return None
        return PredictionSerializer(prediction).data

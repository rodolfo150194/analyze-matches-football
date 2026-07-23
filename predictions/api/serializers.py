"""Serializers for the public read-only API (predictions/api/).

Batch A2 adds serializers for leagues + standings. Batches A3-A5 add
serializers for matches, teams and predictions respectively.
"""

from rest_framework import serializers

from predictions.models import Competition, Team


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

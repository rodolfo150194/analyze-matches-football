"""Query helpers for the public read-only API (predictions/api/).

Team profile computed queries (`GET /api/teams/:id/`): xG trend over the
team's last FINISHED matches, next upcoming fixtures, recent form string,
and the team's latest `TeamStats` row. Kept out of serializers.py/views.py
so the computed queries stay thin and independently testable.
"""

from django.db.models import Q

from predictions.models import Match, Standing, TeamStats


def team_xg_trend(team, limit=6):
    """Last `limit` FINISHED matches' xG for/against, from `team`'s perspective.

    Ordered most-recent-first. Returns fewer than `limit` items (never
    padded) when the team has played fewer FINISHED matches than `limit`.
    """
    matches = Match.objects.filter(
        Q(home_team=team) | Q(away_team=team),
        status='FINISHED',
    ).order_by('-utc_date', '-id')[:limit]

    trend = []
    for match in matches:
        is_home = match.home_team_id == team.id
        trend.append({
            'match_id': match.id,
            'utc_date': match.utc_date,
            'xg_for': match.xg_home if is_home else match.xg_away,
            'xg_against': match.xg_away if is_home else match.xg_home,
        })
    return trend


def upcoming_fixtures(team, limit=2):
    """Next `limit` SCHEDULED/IN_PLAY matches for `team`, soonest first.

    Returns `[]` (never an error) when the team has no upcoming matches.
    """
    return list(
        Match.objects.filter(
            Q(home_team=team) | Q(away_team=team),
            status__in=['SCHEDULED', 'IN_PLAY'],
        ).select_related(
            'competition', 'home_team', 'away_team',
        ).order_by('utc_date', 'id')[:limit]
    )


def team_form(team, limit=5):
    """Recent form string, e.g. "WWDLW" (oldest -> most recent).

    Prefers the official `Standing.form` for the team's current
    competition+season when available and non-empty; otherwise derives it
    from the team's last `limit` FINISHED matches.
    """
    competition = team.competition
    season = competition.current_season if competition else None

    if competition is not None and season is not None:
        standing = Standing.objects.filter(
            team=team, competition=competition, season=season,
        ).order_by('-id').first()
        if standing and standing.form:
            return standing.form

    matches = list(
        Match.objects.filter(
            Q(home_team=team) | Q(away_team=team),
            status='FINISHED',
        ).order_by('-utc_date', '-id')[:limit]
    )
    matches.reverse()  # oldest -> most recent, matching Standing.form convention

    letters = []
    for match in matches:
        result = match.result
        if result is None:
            continue
        is_home = match.home_team_id == team.id
        if result == 'D':
            letters.append('D')
        elif (result == 'H') == is_home:
            letters.append('W')
        else:
            letters.append('L')
    return ''.join(letters)


def current_team_stats(team):
    """Latest `TeamStats` row for `team`'s current competition+season, or None."""
    competition = team.competition
    season = competition.current_season if competition else None
    if competition is None or season is None:
        return None

    return TeamStats.objects.filter(
        team=team, competition=competition, season=season,
    ).order_by('-calculated_at').first()

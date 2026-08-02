"""
Views for predictions app
"""

from django.shortcuts import render, redirect
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.db.models import Q, Count, Sum, F, Case, When, IntegerField
from django.contrib.auth import authenticate, login as auth_login, logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.contrib import messages
from django import forms
from django.views.decorators.csrf import csrf_exempt

from predictions.models import Match, Competition, PlayerStats


@login_required
def matches_list(request):
    """
    Display list of matches with filters for competition and season
    Includes standings table and players table when competition+season selected
    """
    # Get filter parameters from GET request
    competition_code = request.GET.get('competition', '')
    season = request.GET.get('season', '')
    status = request.GET.get('status', '')
    matchday = request.GET.get('matchday', '')
    page = request.GET.get('page', 1)

    # Start with all matches
    matches = Match.objects.select_related(
        'competition', 'home_team', 'away_team'
    ).prefetch_related(
        'player_performances__player',
        'player_performances__team',
        'incidents__player',
        'incidents__team'
    ).all()

    # Apply filters
    selected_competition = None
    if competition_code:
        matches = matches.filter(competition__code=competition_code)
        selected_competition = Competition.objects.filter(code=competition_code).first()

    season_int = None
    if season:
        try:
            season_int = int(season)
            matches = matches.filter(season=season_int)
        except ValueError:
            pass

    if status:
        matches = matches.filter(status=status)

    matchday_int = None
    if matchday:
        try:
            matchday_int = int(matchday)
            matches = matches.filter(matchday=matchday_int)
        except ValueError:
            pass

    # Order by date (most recent first)
    matches = matches.order_by('-utc_date')

    # Pagination
    paginator = Paginator(matches, 25)  # 25 matches per page
    try:
        matches_page = paginator.page(page)
    except PageNotAnInteger:
        matches_page = paginator.page(1)
    except EmptyPage:
        matches_page = paginator.page(paginator.num_pages)

    # Get available competitions for filter dropdown
    competitions = Competition.objects.all().order_by('name')

    # Get available seasons
    available_seasons = Match.objects.values_list('season', flat=True).distinct().order_by('-season')

    # Get available statuses
    status_choices = Match.STATUS_CHOICES

    # Get available matchdays (filtered by competition and season if selected)
    matchdays_query = Match.objects.filter(matchday__isnull=False)
    if competition_code:
        matchdays_query = matchdays_query.filter(competition__code=competition_code)
    if season_int:
        matchdays_query = matchdays_query.filter(season=season_int)

    available_matchdays = matchdays_query.values_list('matchday', flat=True).distinct().order_by('matchday')

    # Calculate standings if competition and season are selected
    standings = None
    if selected_competition and season_int:
        standings = calculate_standings(selected_competition, season_int)

    # Get players if competition and season are selected
    players = []
    if selected_competition and season_int:
        players_qs = PlayerStats.objects.filter(
            competition=selected_competition,
            season=season_int
        ).select_related('player', 'team').order_by('-goals', '-assists', '-xg')[:50]
        players = list(players_qs)  # Force evaluation

    # Prepare data for JavaScript
    import json

    # Convert matches to JSON-safe dict
    matches_data = {}
    for match in matches_page:
        # Get head-to-head history (last 10 matches between these teams)
        h2h_matches = Match.objects.filter(
            Q(home_team=match.home_team, away_team=match.away_team) |
            Q(home_team=match.away_team, away_team=match.home_team),
            status='FINISHED',
            utc_date__lt=match.utc_date  # Only matches before this one
        ).select_related('home_team', 'away_team', 'competition').order_by('-utc_date')[:10]

        h2h_data = []
        for h2h in h2h_matches:
            h2h_data.append({
                'date': h2h.utc_date.strftime('%d/%m/%Y') if h2h.utc_date else '',
                'competition': h2h.competition.code,
                'homeTeam': h2h.home_team.short_name,
                'awayTeam': h2h.away_team.short_name,
                'homeScore': h2h.home_score,
                'awayScore': h2h.away_score,
                'result': h2h.result  # H/D/A
            })

        # Get recent home team matches (last 10)
        home_recent_matches = Match.objects.filter(
            Q(home_team=match.home_team) | Q(away_team=match.home_team),
            status='FINISHED',
            utc_date__lt=match.utc_date
        ).select_related('home_team', 'away_team', 'competition').order_by('-utc_date')[:10]

        home_recent_data = []
        for recent in home_recent_matches:
            is_home = recent.home_team == match.home_team
            home_recent_data.append({
                'date': recent.utc_date.strftime('%d/%m/%Y') if recent.utc_date else '',
                'competition': recent.competition.code,
                'homeTeam': recent.home_team.short_name,
                'awayTeam': recent.away_team.short_name,
                'homeScore': recent.home_score,
                'awayScore': recent.away_score,
                'isHome': is_home,
                'result': recent.result
            })

        # Get recent away team matches (last 10)
        away_recent_matches = Match.objects.filter(
            Q(home_team=match.away_team) | Q(away_team=match.away_team),
            status='FINISHED',
            utc_date__lt=match.utc_date
        ).select_related('home_team', 'away_team', 'competition').order_by('-utc_date')[:10]

        away_recent_data = []
        for recent in away_recent_matches:
            is_home = recent.home_team == match.away_team
            away_recent_data.append({
                'date': recent.utc_date.strftime('%d/%m/%Y') if recent.utc_date else '',
                'competition': recent.competition.code,
                'homeTeam': recent.home_team.short_name,
                'awayTeam': recent.away_team.short_name,
                'homeScore': recent.home_score,
                'awayScore': recent.away_score,
                'isHome': is_home,
                'result': recent.result
            })

        # Get lineups (player performances)
        home_lineup = []
        away_lineup = []
        for perf in match.player_performances.all():
            # Calculate pass accuracy if data available
            pass_accuracy = None
            if perf.passes_attempted and perf.passes_attempted > 0:
                pass_accuracy = round((perf.passes_completed / perf.passes_attempted) * 100, 1)

            player_data = {
                'name': perf.player.name,
                'shortName': perf.player.short_name,
                'position': perf.position,
                'shirtNumber': perf.shirt_number,
                'started': perf.started,
                'substitute': perf.substitute,
                'minutesPlayed': perf.minutes_played,
                'goals': perf.goals,
                'assists': perf.assists,
                'rating': float(perf.rating) if perf.rating else None,
                'xg': float(perf.xg) if perf.xg else None,
                'xa': float(perf.xa) if perf.xa else None,
                'shots': perf.shots,
                'shotsOnTarget': perf.shots_on_target,
                'passesCompleted': perf.passes_completed,
                'passesAttempted': perf.passes_attempted,
                'passAccuracy': pass_accuracy,
                'tackles': perf.tackles,
                'yellowCard': perf.yellow_card,
                'redCard': perf.red_card,
            }
            if perf.team == match.home_team:
                home_lineup.append(player_data)
            else:
                away_lineup.append(player_data)

        # Get match incidents (goals, cards, substitutions)
        incidents_data = []
        for incident in match.incidents.all().order_by('time'):
            incidents_data.append({
                'type': incident.incident_type,
                'time': incident.time,
                'timeAdded': incident.time_added,
                'player': incident.player.short_name if incident.player else None,
                'team': incident.team.short_name if incident.team else None,
                'teamId': incident.team.id if incident.team else None,
                'assistPlayer': incident.assist_player.short_name if incident.assist_player else None,
                'playerIn': incident.player_in.short_name if incident.player_in else None,
                'playerOut': incident.player_out.short_name if incident.player_out else None,
                'scoreHome': incident.score_home,
                'scoreAway': incident.score_away,
            })

        matches_data[str(match.id)] = {  # Convert to string for consistent JSON keys
            'homeTeam': match.home_team.name,
            'awayTeam': match.away_team.name,
            'homeTeamShort': match.home_team.short_name,
            'awayTeamShort': match.away_team.short_name,
            'homeTeamId': match.home_team.id,
            'awayTeamId': match.away_team.id,
            'homeTeamCrest': match.home_team.crest_url if match.home_team.crest_url else None,
            'awayTeamCrest': match.away_team.crest_url if match.away_team.crest_url else None,
            'competition': match.competition.name,
            'date': match.utc_date.strftime('%d/%m/%Y %H:%M') if match.utc_date else '',
            'status': match.get_status_display(),
            'homeScore': match.home_score,
            'awayScore': match.away_score,
            'homeScoreHT': match.home_score_ht,
            'awayScoreHT': match.away_score_ht,
            'referee': match.referee,
            'venue': match.venue,
            'shots': {'home': match.shots_home, 'away': match.shots_away},
            'shotsOnTarget': {'home': match.shots_on_target_home, 'away': match.shots_on_target_away},
            'corners': {'home': match.corners_home, 'away': match.corners_away},
            'possession': {'home': match.possession_home, 'away': match.possession_away},
            'xg': {'home': float(match.xg_home) if match.xg_home else None, 'away': float(match.xg_away) if match.xg_away else None},
            'fouls': {'home': match.fouls_home, 'away': match.fouls_away},
            'yellowCards': {'home': match.yellow_cards_home, 'away': match.yellow_cards_away},
            'redCards': {'home': match.red_cards_home, 'away': match.red_cards_away},
            'offsides': {'home': match.offsides_home, 'away': match.offsides_away},
            'headToHead': h2h_data,
            'homeRecent': home_recent_data,
            'awayRecent': away_recent_data,
            'homeLineup': home_lineup,
            'awayLineup': away_lineup,
            'incidents': incidents_data,
            'momentumGraph': match.momentum_graph if match.momentum_graph else None,
            'shotmapData': match.shotmap_data if match.shotmap_data else None,
            'bestPlayers': match.best_players if match.best_players else None,
        }

    # Convert teams to JSON-safe dict
    teams_data = {}
    if standings:
        for team_standing in standings:
            # Get team_id and ensure it exists
            team_id = team_standing.get('team_id')
            if not team_id:
                continue  # Skip if no team_id

            team = team_standing['team']
            ts = team_standing.get('team_stats')

            # Get players for this team (limit to top 20 by appearances)
            team_players = []
            if selected_competition and season_int:
                players_queryset = PlayerStats.objects.filter(
                    team_id=team_id,
                    competition=selected_competition,
                    season=season_int
                ).select_related('player').order_by('-matches_played', '-goals')[:20]

                for ps in players_queryset:
                    team_players.append({
                        'id': ps.player.id,
                        'name': ps.player.short_name or ps.player.name,
                        'position': ps.player.position,
                        'photo': ps.player.photo if ps.player.photo else None,
                        'matches': ps.matches_played,
                        'goals': ps.goals,
                        'assists': ps.assists,
                        'xg': float(ps.xg) if ps.xg else 0,
                        'rating': float(ps.passes_completed / ps.passes_attempted * 10) if ps.passes_attempted > 0 else None,
                        'minutes': ps.minutes_played,
                    })

            teams_data[str(team_id)] = {  # Convert to string for consistent JSON keys
                'name': team.name,
                'shortName': team.short_name,
                'crestUrl': team.crest_url if team.crest_url else None,
                'manager': ts.get('manager') if ts and ts.get('manager') else (team.manager if team.manager else 'Unknown'),
                'played': team_standing['played'],
                'won': team_standing['won'],
                'drawn': team_standing['drawn'],
                'lost': team_standing['lost'],
                'goalsFor': team_standing['goals_for'],
                'goalsAgainst': team_standing['goals_against'],
                'goalDifference': team_standing['goal_difference'],
                'points': team_standing['points'],
                'cleanSheets': ts['clean_sheets'] if ts else 0,
                'failedToScore': ts['failed_to_score'] if ts else 0,
                'bttsCount': ts['btts_count'] if ts else 0,
                'over25Count': ts['over_25_count'] if ts else 0,
                'avgGoalsFor': float(ts['avg_goals_for']) if ts and ts['avg_goals_for'] else 0,
                'avgGoalsAgainst': float(ts['avg_goals_against']) if ts and ts['avg_goals_against'] else 0,
                'homeWins': ts['home_wins'] if ts else 0,
                'homeDraws': ts['home_draws'] if ts else 0,
                'homeLosses': ts['home_losses'] if ts else 0,
                'homeGoalsFor': ts['home_goals_for'] if ts else 0,
                'homeGoalsAgainst': ts['home_goals_against'] if ts else 0,
                'awayWins': ts['away_wins'] if ts else 0,
                'awayDraws': ts['away_draws'] if ts else 0,
                'awayLosses': ts['away_losses'] if ts else 0,
                'awayGoalsFor': ts['away_goals_for'] if ts else 0,
                'awayGoalsAgainst': ts['away_goals_against'] if ts else 0,
                'avgXgFor': float(ts['avg_xg_for']) if ts and ts['avg_xg_for'] else 0,
                'avgXgAgainst': float(ts['avg_xg_against']) if ts and ts['avg_xg_against'] else 0,
                'xgOverperformance': float(ts['xg_overperformance']) if ts and ts['xg_overperformance'] else 0,
                'players': team_players,
            }

    # Convert players to JSON-safe dict
    players_data = {}
    for player_stat in players:
        players_data[str(player_stat.id)] = {  # Convert to string for consistent JSON keys
            'name': player_stat.player.name,
            'team': player_stat.team.short_name,
            'position': player_stat.player.position,
            'nationality': player_stat.player.nationality or '-',
            'matches': player_stat.matches_played,
            'minutes': player_stat.minutes_played,
            'goals': player_stat.goals,
            'assists': player_stat.assists,
            'xg': float(player_stat.xg) if player_stat.xg else 0,
            'xa': float(player_stat.xa) if player_stat.xa else 0,
            'shots': player_stat.shots_total,
            'shotsOnTarget': player_stat.shots_on_target,
            'yellowCards': player_stat.yellow_cards,
            'redCards': player_stat.red_cards,
            'tackles': player_stat.tackles,
            'interceptions': player_stat.interceptions,
            'passes': player_stat.passes_completed,
            'passAccuracy': float(player_stat.pass_completion_pct) if player_stat.pass_completion_pct else 0,
            'keyPasses': player_stat.key_passes,
            'dribbles': player_stat.dribbles_completed,
            'foulsDrawn': player_stat.fouls_drawn,
        }

    context = {
        'matches': matches_page,
        'competitions': competitions,
        'available_seasons': available_seasons,
        'available_matchdays': available_matchdays,
        'status_choices': status_choices,
        'selected_competition': competition_code,
        'selected_season': season,
        'selected_matchday': matchday,
        'selected_status': status,
        'total_matches': paginator.count,
        'standings': standings,
        'players': players,
        'show_additional_tables': bool(selected_competition and season_int),
        'matches_data_json': json.dumps(matches_data),
        'teams_data_json': json.dumps(teams_data),
        'players_data_json': json.dumps(players_data),
    }

    return render(request, 'predictions/matches_list.html', context)


def calculate_standings(competition, season):
    """
    Calculate standings table for a competition and season
    Returns list of dicts with team standings and TeamStats
    """
    from predictions.models import TeamStats

    # All matches of this competition+season (any status): used both to
    # collect every participating team and, once filtered to FINISHED with
    # scores, to tally the standings.
    matches = Match.objects.filter(
        competition=competition,
        season=season,
    ).select_related('home_team', 'away_team')

    # TeamStats for the season, fetched once and reused both to collect any
    # extra teams and to attach the per-team stats payload below.
    team_stats_objs = {
        ts.team_id: ts for ts in TeamStats.objects.filter(
            competition=competition,
            season=season,
        ).select_related('team')
    }

    # Every team that belongs to the competition+season: participants of any
    # scheduled/finished match plus TeamStats rows. Teams that haven't played
    # a FINISHED match yet get a zeroed row, so the table shows the full
    # field early in a season instead of only the teams that have points.
    teams = {}
    for match in matches:
        teams.setdefault(match.home_team_id, match.home_team)
        teams.setdefault(match.away_team_id, match.away_team)
    for team_id, ts in team_stats_objs.items():
        teams.setdefault(team_id, ts.team)

    # Dictionary to store team stats
    teams_stats = {
        team_id: {
            'team': team,
            'team_id': team_id,
            'played': 0,
            'won': 0,
            'drawn': 0,
            'lost': 0,
            'goals_for': 0,
            'goals_against': 0,
            'goal_difference': 0,
            'points': 0,
        }
        for team_id, team in teams.items()
    }

    for match in matches:
        # Only finished matches with scores count towards the table
        if match.status != 'FINISHED' or match.home_score is None or match.away_score is None:
            continue

        # Update stats
        home_stats = teams_stats[match.home_team_id]
        away_stats = teams_stats[match.away_team_id]

        home_stats['played'] += 1
        away_stats['played'] += 1

        home_stats['goals_for'] += match.home_score
        home_stats['goals_against'] += match.away_score
        away_stats['goals_for'] += match.away_score
        away_stats['goals_against'] += match.home_score

        # Determine result
        if match.home_score > match.away_score:  # Home win
            home_stats['won'] += 1
            home_stats['points'] += 3
            away_stats['lost'] += 1
        elif match.home_score < match.away_score:  # Away win
            away_stats['won'] += 1
            away_stats['points'] += 3
            home_stats['lost'] += 1
        else:  # Draw
            home_stats['drawn'] += 1
            away_stats['drawn'] += 1
            home_stats['points'] += 1
            away_stats['points'] += 1

        # Update goal difference
        home_stats['goal_difference'] = home_stats['goals_for'] - home_stats['goals_against']
        away_stats['goal_difference'] = away_stats['goals_for'] - away_stats['goals_against']

    # Add TeamStats data to each team
    for team_id, stats in teams_stats.items():
        if team_id in team_stats_objs:
            ts = team_stats_objs[team_id]
            stats['team_stats'] = {
                'manager': ts.manager,
                'clean_sheets': ts.clean_sheets,
                'failed_to_score': ts.failed_to_score,
                'btts_count': ts.btts_count,
                'over_25_count': ts.over_25_count,
                'avg_goals_for': ts.avg_goals_for,
                'avg_goals_against': ts.avg_goals_against,
                'home_wins': ts.home_wins,
                'home_draws': ts.home_draws,
                'home_losses': ts.home_losses,
                'home_goals_for': ts.home_goals_for,
                'home_goals_against': ts.home_goals_against,
                'away_wins': ts.away_wins,
                'away_draws': ts.away_draws,
                'away_losses': ts.away_losses,
                'away_goals_for': ts.away_goals_for,
                'away_goals_against': ts.away_goals_against,
                'avg_xg_for': ts.avg_xg_for,
                'avg_xg_against': ts.avg_xg_against,
                'xg_overperformance': ts.xg_overperformance,
            }
        else:
            stats['team_stats'] = None

    # Convert to list and sort by points, then goal difference, then goals
    # scored, then name (deterministic tiebreak so unplayed teams -- all 0s --
    # line up alphabetically instead of in dict/insertion order).
    standings_list = list(teams_stats.values())
    standings_list.sort(
        key=lambda x: (
            -x['points'], -x['goal_difference'], -x['goals_for'],
            x['team'].name.lower(),
        ),
    )

    # Add position
    for i, team_stats in enumerate(standings_list, 1):
        team_stats['position'] = i

    return standings_list


# ============================================================================
# Authentication Views
# ============================================================================

class CustomUserCreationForm(UserCreationForm):
    """
    Custom registration form with email field
    """
    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(attrs={'class': 'form-control'})
    )

    class Meta:
        from django.contrib.auth.models import User
        model = User
        fields = ('username', 'email', 'password1', 'password2')

    def clean_email(self):
        from django.contrib.auth.models import User
        email = self.cleaned_data.get('email')
        if User.objects.filter(email=email).exists():
            raise forms.ValidationError('This email address is already registered.')
        return email


def login_view(request):
    """
    Handle user login
    """
    # Redirect if already logged in
    if request.user.is_authenticated:
        return redirect('predictions:matches_list')

    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')
        remember_me = request.POST.get('remember_me')

        # Authenticate user
        user = authenticate(request, username=username, password=password)

        if user is not None:
            auth_login(request, user)

            # Set session expiry
            if not remember_me:
                # Session expires when browser closes
                request.session.set_expiry(0)
            else:
                # Session expires in 2 weeks
                request.session.set_expiry(1209600)

            messages.success(request, f'Welcome back, {user.username}!')

            # Redirect to next page or matches list
            next_url = request.POST.get('next') or request.GET.get('next') or 'predictions:matches_list'
            return redirect(next_url)
        else:
            messages.error(request, 'Invalid username or password.')

    # Pass 'next' parameter to template
    next_url = request.GET.get('next', '')

    return render(request, 'predictions/login.html', {'next': next_url})


def register_view(request):
    """
    Handle user registration
    """
    # Redirect if already logged in
    if request.user.is_authenticated:
        return redirect('predictions:matches_list')

    if request.method == 'POST':
        form = CustomUserCreationForm(request.POST)

        if form.is_valid():
            user = form.save()
            messages.success(request, 'Account created successfully! Please log in.')
            return redirect('predictions:login')
        else:
            # Form errors will be displayed in the template
            pass
    else:
        form = CustomUserCreationForm()

    return render(request, 'predictions/register.html', {'form': form})


def logout_view(request):
    """
    Handle user logout
    """
    username = request.user.username if request.user.is_authenticated else None
    auth_logout(request)

    if username:
        messages.info(request, f'You have been logged out, {username}.')
    else:
        messages.info(request, 'You have been logged out.')

    return redirect('predictions:login')


# ============================================================================
# Predictions View
# ============================================================================

@login_required
def predictions_view(request):
    """
    Display list of predictions for upcoming matches
    Filters: competition, date range
    Shows model probabilities, market predictions, and confidence levels
    """
    from django.utils import timezone
    from datetime import timedelta

    # Get filter parameters from GET request
    competition_code = request.GET.get('competition', '')
    date_range = request.GET.get('date_range', '7')  # Default: 7 days
    page = request.GET.get('page', 1)

    # Convert date_range to integer
    try:
        days = int(date_range)
    except ValueError:
        days = 7  # Default to 7 days

    # Calculate date range
    start_date = timezone.now()
    end_date = start_date + timedelta(days=days)

    # Query matches with predictions
    matches = Match.objects.select_related(
        'competition', 'home_team', 'away_team'
    ).prefetch_related(
        'predictions'  # Prefetch all related predictions
    ).filter(
        status__in=['SCHEDULED', 'TIMED'],
        utc_date__gte=start_date,
        utc_date__lte=end_date
    )

    # Filter by competition if selected
    if competition_code:
        matches = matches.filter(competition__code=competition_code)

    # Order by date
    matches = matches.order_by('utc_date')

    # Pagination
    paginator = Paginator(matches, 25)  # 25 matches per page
    try:
        matches_page = paginator.page(page)
    except PageNotAnInteger:
        matches_page = paginator.page(1)
    except EmptyPage:
        matches_page = paginator.page(paginator.num_pages)

    # Get available competitions for dropdown
    competitions = Competition.objects.all().order_by('name')

    # Prepare context data
    context = {
        'matches': matches_page,
        'competitions': competitions,
        'selected_competition': competition_code,
        'selected_date_range': str(days),
        'total_matches': paginator.count,
        'date_range_options': [
            {'value': '3', 'label': 'Next 3 days'},
            {'value': '7', 'label': 'Next 7 days'},
            {'value': '14', 'label': 'Next 14 days'},
            {'value': '30', 'label': 'Next 30 days'},
        ]
    }

    return render(request, 'predictions/predictions.html', context)


# ============================================================================
# Import Configuration Views
# ============================================================================

import json
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods




# ============================================================================
# BETTING TRACKING VIEWS
# ============================================================================
"""
Betting Tracking Views
Class-based views for bet management and performance dashboard
"""

from django.views.generic import ListView, CreateView, UpdateView, DetailView, TemplateView, DeleteView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.urls import reverse_lazy
from django.shortcuts import redirect, get_object_or_404
from django.contrib import messages
from django.db.models import Q, Sum, Count, Avg, F, Case, When, DecimalField
from django.utils import timezone
from django.http import JsonResponse
from datetime import timedelta
from decimal import Decimal
import json

from predictions.models import Bet, Bankroll, Match, Prediction, Competition


# ============================================================================
# BET LIST VIEW
# ============================================================================

class BetListView(LoginRequiredMixin, ListView):
    """
    Display all bets with filters
    Filters: status, bet_type, competition, date range, source
    """
    model = Bet
    template_name = 'predictions/bet_list.html'
    context_object_name = 'bets'
    paginate_by = 25

    def get_queryset(self):
        # Get user's bets
        queryset = Bet.objects.filter(
            user=self.request.user
        ).select_related(
            'match__home_team',
            'match__away_team',
            'match__competition',
            'prediction',
            'bankroll'
        ).order_by('-created_at')

        # Apply filters
        status = self.request.GET.get('status', '')
        bet_type = self.request.GET.get('bet_type', '')
        competition = self.request.GET.get('competition', '')
        source = self.request.GET.get('source', '')
        date_from = self.request.GET.get('date_from', '')
        date_to = self.request.GET.get('date_to', '')

        if status:
            queryset = queryset.filter(status=status)
        if bet_type:
            queryset = queryset.filter(bet_type=bet_type)
        if competition:
            queryset = queryset.filter(match__competition__code=competition)
        if source:
            queryset = queryset.filter(source=source)
        if date_from:
            queryset = queryset.filter(created_at__gte=date_from)
        if date_to:
            queryset = queryset.filter(created_at__lte=date_to)

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Add filter options
        context['status_choices'] = Bet.BET_STATUS_CHOICES
        context['bet_type_choices'] = Bet.BET_TYPE_CHOICES
        context['source_choices'] = Bet.BET_SOURCE_CHOICES
        context['competitions'] = Competition.objects.all()

        # Add summary statistics
        user_bets = Bet.objects.filter(user=self.request.user)
        context['total_bets'] = user_bets.count()
        context['pending_bets'] = user_bets.filter(status='PENDING').count()
        context['won_bets'] = user_bets.filter(status='WON').count()
        context['lost_bets'] = user_bets.filter(status='LOST').count()

        # Calculate win rate
        settled_count = user_bets.filter(status__in=['WON', 'LOST']).count()
        if settled_count > 0:
            context['win_rate'] = (context['won_bets'] / settled_count) * 100
        else:
            context['win_rate'] = 0

        # Bankroll info
        bankroll, created = Bankroll.objects.get_or_create(
            user=self.request.user,
            defaults={'initial_balance': Decimal('1000')}
        )
        context['bankroll'] = bankroll

        return context


# ============================================================================
# BET CREATE VIEWS
# ============================================================================

class BetCreateManualView(LoginRequiredMixin, CreateView):
    """
    Manual bet creation form
    User enters all bet details manually
    """
    model = Bet
    template_name = 'predictions/bet_form.html'
    fields = [
        'match', 'bet_type', 'stake', 'odds', 'handicap_value',
        'bookmaker', 'notes'
    ]
    success_url = reverse_lazy('predictions:bet_list')

    def form_valid(self, form):
        # Get or create bankroll
        bankroll, created = Bankroll.objects.get_or_create(
            user=self.request.user,
            defaults={'initial_balance': Decimal('1000')}
        )

        # Set user and bankroll
        form.instance.user = self.request.user
        form.instance.bankroll = bankroll
        form.instance.source = 'MANUAL'

        # Calculate implied probability and edge if prediction exists
        match = form.instance.match
        try:
            prediction = match.predictions.first()

            if prediction:
                form.instance.prediction = prediction

                # Calculate based on bet type
                if form.instance.bet_type == '1X2_HOME':
                    form.instance.model_probability = prediction.prob_home
                elif form.instance.bet_type == '1X2_DRAW':
                    form.instance.model_probability = prediction.prob_draw
                elif form.instance.bet_type == '1X2_AWAY':
                    form.instance.model_probability = prediction.prob_away
                elif form.instance.bet_type == 'OVER_25':
                    form.instance.model_probability = prediction.prob_over_25
                elif form.instance.bet_type == 'BTTS_YES':
                    form.instance.model_probability = prediction.prob_btts

                # Calculate implied probability and edge
                if form.instance.model_probability:
                    form.instance.implied_probability = 1 / form.instance.odds
                    form.instance.edge = form.instance.model_probability - form.instance.implied_probability
        except Exception as e:
            pass  # No prediction available

        messages.success(self.request, 'Bet registered successfully!')
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form_title'] = 'Register Manual Bet'

        # Get upcoming matches
        context['upcoming_matches'] = Match.objects.filter(
            status__in=['SCHEDULED', 'TIMED'],
            utc_date__gte=timezone.now()
        ).select_related(
            'home_team', 'away_team', 'competition'
        ).order_by('utc_date')[:50]

        return context


# ============================================================================
# BET DETAIL VIEW
# ============================================================================

class BetDetailView(LoginRequiredMixin, DetailView):
    """
    View individual bet details
    """
    model = Bet
    template_name = 'predictions/bet_detail.html'
    context_object_name = 'bet'

    def get_queryset(self):
        # Only show user's own bets
        return Bet.objects.filter(user=self.request.user).select_related(
            'match__home_team',
            'match__away_team',
            'match__competition',
            'prediction',
            'bankroll'
        )


# ============================================================================
# BET UPDATE VIEW
# ============================================================================

class BetUpdateView(LoginRequiredMixin, UpdateView):
    """
    Edit bet (only if PENDING)
    """
    model = Bet
    template_name = 'predictions/bet_form.html'
    fields = ['stake', 'odds', 'handicap_value', 'notes']
    success_url = reverse_lazy('predictions:bet_list')

    def get_queryset(self):
        # Only allow editing PENDING bets
        return Bet.objects.filter(
            user=self.request.user,
            status='PENDING'
        )

    def form_valid(self, form):
        # Recalculate implied probability and edge
        form.instance.implied_probability = 1 / form.instance.odds
        if form.instance.model_probability:
            form.instance.edge = form.instance.model_probability - form.instance.implied_probability

        messages.success(self.request, 'Bet updated successfully!')
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form_title'] = 'Edit Bet'
        return context


# ============================================================================
# BET DELETE VIEW
# ============================================================================

class BetDeleteView(LoginRequiredMixin, DeleteView):
    """
    Delete bet (only if PENDING)
    """
    model = Bet
    template_name = 'predictions/bet_confirm_delete.html'
    success_url = reverse_lazy('predictions:bet_list')

    def get_queryset(self):
        # Only allow deleting PENDING bets
        return Bet.objects.filter(
            user=self.request.user,
            status='PENDING'
        )

    def delete(self, request, *args, **kwargs):
        messages.success(request, 'Bet deleted successfully!')
        return super().delete(request, *args, **kwargs)


# ============================================================================
# BET SETTLE VIEW
# ============================================================================

class BetSettleView(LoginRequiredMixin, TemplateView):
    """
    Settle bet manually (mark as WON/LOST/VOID)
    Also supports auto-settle based on match result
    """
    template_name = 'predictions/bet_settle.html'

    def get(self, request, pk):
        bet = get_object_or_404(Bet, pk=pk, user=request.user)

        # Try auto-settle if match is finished
        if bet.match.status == 'FINISHED' and not bet.is_settled:
            result = bet.settle()
            if result:
                messages.success(request, f'Bet auto-settled as {bet.status}')
                return redirect('predictions:bet_detail', pk=pk)

        return self.render_to_response({'bet': bet})

    def post(self, request, pk):
        bet = get_object_or_404(Bet, pk=pk, user=request.user)

        status = request.POST.get('status')
        if status in ['WON', 'LOST', 'VOID', 'PUSH']:
            bet.status = status
            bet.settled_at = timezone.now()
            bet.save()

            messages.success(request, f'Bet marked as {status}')
        else:
            messages.error(request, 'Invalid status')

        return redirect('predictions:bet_detail', pk=pk)


# ============================================================================
# DASHBOARD VIEW
# ============================================================================

class DashboardView(LoginRequiredMixin, TemplateView):
    """
    Performance dashboard with charts and metrics
    """
    template_name = 'predictions/dashboard.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        user_bets = Bet.objects.filter(user=self.request.user)

        # Get bankroll
        bankroll, _ = Bankroll.objects.get_or_create(
            user=self.request.user,
            defaults={'initial_balance': Decimal('1000')}
        )
        context['bankroll'] = bankroll

        # Basic metrics
        context['total_bets'] = user_bets.count()
        settled_bets = user_bets.filter(status__in=['WON', 'LOST'])
        context['settled_count'] = settled_bets.count()
        context['pending_count'] = user_bets.filter(status='PENDING').count()

        won_count = user_bets.filter(status='WON').count()
        lost_count = user_bets.filter(status='LOST').count()

        context['won_count'] = won_count
        context['lost_count'] = lost_count

        # Win rate
        if context['settled_count'] > 0:
            context['win_rate'] = (won_count / context['settled_count']) * 100
        else:
            context['win_rate'] = 0

        # Profit/Loss
        context['profit_loss'] = bankroll.profit_loss
        context['roi'] = bankroll.roi

        # Yield (profit / total staked * 100)
        total_staked = bankroll.total_staked
        context['total_staked'] = total_staked
        if total_staked > 0:
            context['yield'] = (float(bankroll.profit_loss) / float(total_staked)) * 100
        else:
            context['yield'] = 0

        # Analysis by market (bet_type)
        market_stats = settled_bets.values('bet_type').annotate(
            count=Count('id'),
            won=Count('id', filter=Q(status='WON')),
            total_staked=Sum('stake'),
            total_profit=Sum(
                Case(
                    When(status='WON', then=F('stake') * (F('odds') - 1)),
                    When(status='LOST', then=-F('stake')),
                    default=Decimal('0'),
                    output_field=DecimalField()
                )
            )
        ).order_by('-count')

        # Calculate ROI and Win Rate for each market
        market_stats_list = []
        for stat in market_stats:
            win_rate = (stat['won'] / stat['count']) * 100 if stat['count'] > 0 else 0
            roi = (stat['total_profit'] / stat['total_staked']) * 100 if stat['total_staked'] > 0 else 0
            market_stats_list.append({
                'bet_type': stat['bet_type'],
                'bet_type_display': dict(Bet.BET_TYPE_CHOICES).get(stat['bet_type'], stat['bet_type']),
                'count': stat['count'],
                'won': stat['won'],
                'total_staked': stat['total_staked'],
                'total_profit': stat['total_profit'],
                'win_rate': win_rate,
                'roi': roi
            })

        context['market_stats'] = market_stats_list
        context['market_stats_json'] = json.dumps(market_stats_list, default=str)

        # Analysis by competition
        competition_stats = settled_bets.values(
            'match__competition__code',
            'match__competition__name'
        ).annotate(
            count=Count('id'),
            won=Count('id', filter=Q(status='WON')),
            total_staked=Sum('stake'),
            total_profit=Sum(
                Case(
                    When(status='WON', then=F('stake') * (F('odds') - 1)),
                    When(status='LOST', then=-F('stake')),
                    default=Decimal('0'),
                    output_field=DecimalField()
                )
            )
        ).order_by('-count')

        # Calculate ROI and Win Rate for each competition
        competition_stats_list = []
        for stat in competition_stats:
            win_rate = (stat['won'] / stat['count']) * 100 if stat['count'] > 0 else 0
            roi = (stat['total_profit'] / stat['total_staked']) * 100 if stat['total_staked'] > 0 else 0
            competition_stats_list.append({
                'code': stat['match__competition__code'],
                'name': stat['match__competition__name'],
                'count': stat['count'],
                'won': stat['won'],
                'total_profit': stat['total_profit'],
                'win_rate': win_rate,
                'roi': roi
            })

        context['competition_stats'] = competition_stats_list
        context['competition_stats_json'] = json.dumps(competition_stats_list, default=str)

        # Cumulative profit over time (for chart)
        bets_chronological = settled_bets.order_by('settled_at')
        cumulative_profit = []
        running_total = 0

        for bet in bets_chronological:
            running_total += float(bet.profit)
            cumulative_profit.append({
                'date': bet.settled_at.strftime('%Y-%m-%d') if bet.settled_at else '',
                'profit': running_total
            })

        context['cumulative_profit_json'] = json.dumps(cumulative_profit)

        # Recent bets (last 10)
        context['recent_bets'] = user_bets.order_by('-created_at')[:10]

        return context


# ============================================================================
# BACKTEST VIEW (placeholder - full implementation in management command)
# ============================================================================

class BacktestView(LoginRequiredMixin, TemplateView):
    """
    Configure and run backtesting
    """
    template_name = 'predictions/backtest.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['competitions'] = Competition.objects.all()
        return context


# ============================================================================
# ODDS ANALYSIS VIEW
# ============================================================================

@login_required
def analyze_odds_view(request):
    """
    Analyze current odds and find top 5 value bets
    Filters: odds between 1.5 and 2.5, ordered by edge
    Returns JSON with best bets
    """
    import os
    import requests
    from decimal import Decimal

    # Get parameters
    days = int(request.GET.get('days', 7))
    competitions = request.GET.get('competitions', 'PL,PD,BL1,SA,FL1').split(',')
    min_odds = float(request.GET.get('min_odds', 1.5))
    max_odds = float(request.GET.get('max_odds', 2.5))
    min_edge = float(request.GET.get('min_edge', 0.03))
    top_n = int(request.GET.get('top_n', 5))

    # Check API key
    api_key = os.getenv('API_KEY_ODDS')
    if not api_key:
        return JsonResponse({
            'error': 'API_KEY_ODDS not configured',
            'status': 'error'
        }, status=400)

    # Competition mapping
    SPORT_KEYS = {
        'PL': 'soccer_epl',
        'PD': 'soccer_spain_la_liga',
        'BL1': 'soccer_germany_bundesliga',
        'SA': 'soccer_italy_serie_a',
        'FL1': 'soccer_france_ligue_one',
        'CL': 'soccer_uefa_champs_league',
    }

    # Value bet analysis functions (from get_odds.py)
    def calculate_implied_probability(odds):
        return 1 / odds

    def calculate_edge(model_prob, implied_prob):
        return model_prob - implied_prob

    def analyze_bet(model_prob, odds, outcome, min_edge_threshold):
        implied_prob = calculate_implied_probability(odds)
        edge = calculate_edge(model_prob, implied_prob)
        is_value = edge >= min_edge_threshold

        return {
            'outcome': outcome,
            'model_prob': model_prob,
            'odds': odds,
            'implied_prob': implied_prob,
            'edge': edge,
            'is_value': is_value
        }

    # Collect all value bets
    all_value_bets = []
    debug_info = {
        'total_events_checked': 0,
        'matches_found': 0,
        'predictions_found': 0,
        'odds_in_range': 0,
        'bets_analyzed': 0
    }

    for comp_code in competitions:
        if comp_code not in SPORT_KEYS:
            continue

        sport_key = SPORT_KEYS[comp_code]

        try:
            # Get odds from API
            url = f"https://api.the-odds-api.com/v4/sports/{sport_key}/odds"
            params = {
                'apiKey': api_key,
                'regions': 'eu,us',
                'markets': 'h2h,totals',  # Only valid markets for soccer
                'oddsFormat': 'decimal'
            }

            response = requests.get(url, params=params, timeout=30)

            # Handle API errors gracefully
            if response.status_code == 422:
                # Invalid market parameters, skip this competition
                continue

            response.raise_for_status()
            events = response.json()

            debug_info['total_events_checked'] += len(events)

            for event in events:
                home_team_name = event.get('home_team')
                away_team_name = event.get('away_team')

                # Find match in database
                from django.utils import timezone
                from datetime import timedelta

                match = Match.objects.filter(
                    home_team__name__icontains=home_team_name.split()[-1],
                    away_team__name__icontains=away_team_name.split()[-1],
                    status__in=['SCHEDULED', 'TIMED'],
                    utc_date__gte=timezone.now(),
                    utc_date__lte=timezone.now() + timedelta(days=days)
                ).select_related('home_team', 'away_team', 'competition').first()

                if not match:
                    continue

                debug_info['matches_found'] += 1

                # Get prediction
                from predictions.models import Prediction
                prediction = Prediction.objects.filter(match=match).first()

                if not prediction:
                    continue

                debug_info['predictions_found'] += 1

                bookmakers = event.get('bookmakers', [])
                if not bookmakers:
                    continue

                markets = bookmakers[0].get('markets', [])

                # Analyze H2H market (1X2)
                h2h_market = next((m for m in markets if m['key'] == 'h2h'), None)
                if h2h_market:
                    outcomes = h2h_market.get('outcomes', [])
                    if len(outcomes) >= 3:
                        odds_map = {o['name']: o['price'] for o in outcomes}
                        home_odds = odds_map.get(home_team_name)
                        away_odds = odds_map.get(away_team_name)

                        # Find draw odds
                        draw_odds = None
                        for name, odds in odds_map.items():
                            if name.lower() in ['draw', 'tie', 'empate']:
                                draw_odds = odds
                                break
                        if draw_odds is None and len(odds_map) == 3:
                            draw_odds = [v for k, v in odds_map.items()
                                        if k not in [home_team_name, away_team_name]][0]

                        # Analyze each outcome
                        if home_odds:
                            debug_info['bets_analyzed'] += 1
                            if min_odds <= home_odds <= max_odds:
                                debug_info['odds_in_range'] += 1
                                bet = analyze_bet(prediction.prob_home, home_odds, 'Home Win', min_edge)
                                if bet['is_value']:
                                    all_value_bets.append({
                                        **bet,
                                        'match': f"{match.home_team.short_name} vs {match.away_team.short_name}",
                                        'competition': match.competition.code,
                                        'date': match.utc_date.strftime('%d/%m %H:%M'),
                                        'market': '1X2'
                                    })

                        if draw_odds:
                            debug_info['bets_analyzed'] += 1
                            if min_odds <= draw_odds <= max_odds:
                                debug_info['odds_in_range'] += 1
                                bet = analyze_bet(prediction.prob_draw, draw_odds, 'Draw', min_edge)
                                if bet['is_value']:
                                    all_value_bets.append({
                                        **bet,
                                        'match': f"{match.home_team.short_name} vs {match.away_team.short_name}",
                                        'competition': match.competition.code,
                                        'date': match.utc_date.strftime('%d/%m %H:%M'),
                                        'market': '1X2'
                                    })

                        if away_odds:
                            debug_info['bets_analyzed'] += 1
                            if min_odds <= away_odds <= max_odds:
                                debug_info['odds_in_range'] += 1
                                bet = analyze_bet(prediction.prob_away, away_odds, 'Away Win', min_edge)
                                if bet['is_value']:
                                    all_value_bets.append({
                                        **bet,
                                        'match': f"{match.home_team.short_name} vs {match.away_team.short_name}",
                                        'competition': match.competition.code,
                                        'date': match.utc_date.strftime('%d/%m %H:%M'),
                                        'market': '1X2'
                                    })

                # Analyze Totals market (Over/Under 2.5)
                totals_market = next((m for m in markets if m['key'] == 'totals'), None)
                if totals_market and prediction.prob_over_25:
                    outcomes = totals_market.get('outcomes', [])
                    for outcome in outcomes:
                        if outcome.get('point') == 2.5:
                            if outcome['name'] == 'Over':
                                over_odds = outcome['price']
                                if min_odds <= over_odds <= max_odds:
                                    bet = analyze_bet(prediction.prob_over_25, over_odds, 'Over 2.5', min_edge)
                                    if bet['is_value']:
                                        all_value_bets.append({
                                            **bet,
                                            'match': f"{match.home_team.short_name} vs {match.away_team.short_name}",
                                            'competition': match.competition.code,
                                            'date': match.utc_date.strftime('%d/%m %H:%M'),
                                            'market': 'Totals'
                                        })

                            elif outcome['name'] == 'Under':
                                under_odds = outcome['price']
                                if min_odds <= under_odds <= max_odds:
                                    bet = analyze_bet(1 - prediction.prob_over_25, under_odds, 'Under 2.5', min_edge)
                                    if bet['is_value']:
                                        all_value_bets.append({
                                            **bet,
                                            'match': f"{match.home_team.short_name} vs {match.away_team.short_name}",
                                            'competition': match.competition.code,
                                            'date': match.utc_date.strftime('%d/%m %H:%M'),
                                            'market': 'Totals'
                                        })

                # Analyze BTTS market (if available)
                # Note: BTTS may not be available in all regions/plans
                btts_market = next((m for m in markets if m['key'] == 'btts'), None)
                if btts_market and prediction.prob_btts:
                    outcomes = btts_market.get('outcomes', [])
                    for outcome in outcomes:
                        if outcome['name'].lower() in ['yes', 'both teams to score']:
                            btts_yes_odds = outcome['price']
                            if min_odds <= btts_yes_odds <= max_odds:
                                bet = analyze_bet(prediction.prob_btts, btts_yes_odds, 'BTTS Yes', min_edge)
                                if bet['is_value']:
                                    all_value_bets.append({
                                        **bet,
                                        'match': f"{match.home_team.short_name} vs {match.away_team.short_name}",
                                        'competition': match.competition.code,
                                        'date': match.utc_date.strftime('%d/%m %H:%M'),
                                        'market': 'BTTS'
                                    })

                        elif outcome['name'].lower() in ['no', 'neither team to score']:
                            btts_no_odds = outcome['price']
                            if min_odds <= btts_no_odds <= max_odds:
                                bet = analyze_bet(1 - prediction.prob_btts, btts_no_odds, 'BTTS No', min_edge)
                                if bet['is_value']:
                                    all_value_bets.append({
                                        **bet,
                                        'match': f"{match.home_team.short_name} vs {match.away_team.short_name}",
                                        'competition': match.competition.code,
                                        'date': match.utc_date.strftime('%d/%m %H:%M'),
                                        'market': 'BTTS'
                                    })

        except Exception as e:
            continue

    # Sort by edge (descending) and get top N
    all_value_bets.sort(key=lambda x: x['edge'], reverse=True)
    top_bets = all_value_bets[:top_n]

    # Format for JSON response
    formatted_bets = []
    for i, bet in enumerate(top_bets, 1):
        formatted_bets.append({
            'rank': i,
            'match': bet['match'],
            'competition': bet['competition'],
            'date': bet['date'],
            'market': bet['market'],
            'outcome': bet['outcome'],
            'odds': round(bet['odds'], 2),
            'model_prob': round(bet['model_prob'] * 100, 1),
            'implied_prob': round(bet['implied_prob'] * 100, 1),
            'edge': round(bet['edge'] * 100, 1),
        })

    return JsonResponse({
        'status': 'success',
        'total_value_bets': len(all_value_bets),
        'top_bets': formatted_bets,
        'filters': {
            'min_odds': min_odds,
            'max_odds': max_odds,
            'min_edge': min_edge,
            'days': days,
            'competitions': competitions
        },
        'debug': debug_info
    })


# ============================================================================
# LLM MATCHDAY ANALYSIS VIEW
# ============================================================================

@login_required
def llm_analysis_view(request):
    """
    Display form for LLM-based matchday analysis
    """
    from predictions.models import LLMAnalysis

    competitions = [
        {'code': 'PL', 'name': 'Premier League'},
        {'code': 'PD', 'name': 'La Liga'},
        {'code': 'BL1', 'name': 'Bundesliga'},
        {'code': 'SA', 'name': 'Serie A'},
        {'code': 'FL1', 'name': 'Ligue 1'},
        {'code': 'CL', 'name': 'Champions League'},
    ]

    models = [
        'llama-3.3-70b-versatile',
        'llama-3.1-70b-versatile',
        'moonshotai/kimi-k2-instruct-0905',
    ]

    # Get recent analyses
    recent_analyses = LLMAnalysis.objects.select_related(
        'competition', 'match', 'match__home_team', 'match__away_team'
    ).prefetch_related('value_bets').order_by('-analyzed_at')[:20]

    context = {
        'competitions': competitions,
        'models': models,
        'recent_analyses': recent_analyses,
    }

    return render(request, 'predictions/llm_analysis.html', context)


@login_required
def llm_analysis_detail(request, analysis_id):
    """
    Display detailed view of a specific LLM analysis
    """
    from predictions.models import LLMAnalysis
    from django.shortcuts import get_object_or_404

    analysis = get_object_or_404(
        LLMAnalysis.objects.select_related(
            'competition', 'match', 'match__home_team', 'match__away_team'
        ).prefetch_related('value_bets'),
        id=analysis_id
    )

    context = {
        'analysis': analysis,
    }

    return render(request, 'predictions/llm_analysis_detail.html', context)


@login_required
@require_http_methods(["POST"])
def llm_analysis_run(request):
    """
    Run LLM analysis via AJAX
    This can take 60-90 seconds, so we run it async
    """
    import subprocess
    import sys

    # Get parameters from POST
    competition = request.POST.get('competition', 'PL')
    round_num = request.POST.get('round', '20')
    season = request.POST.get('season', '2025')
    fetch_odds = request.POST.get('fetch_odds') == 'true'
    only_upcoming = request.POST.get('only_upcoming') == 'true'
    markets = request.POST.get('markets', '1X2,GOALS')
    bankroll = request.POST.get('bankroll', '1000')
    temperature = request.POST.get('temperature', '0.2')
    model = request.POST.get('model', 'llama-3.3-70b-versatile')

    # Build command
    cmd = [
        sys.executable,
        'manage.py',
        'analyze_matchday_live',
        '--competition', competition,
        '--round', round_num,
        '--season', season,
        '--bankroll', bankroll,
        '--temperature', temperature,
        '--model', model,
        '--markets', markets,
    ]

    if fetch_odds:
        cmd.append('--fetch-odds')

    if only_upcoming:
        cmd.append('--only-upcoming')

    try:
        # Run command and capture output
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=180,  # 3 minutes max
            check=False
        )

        output = result.stdout + result.stderr

        # Try to extract JSON from output between markers
        try:
            json_start = output.find('JSON_OUTPUT_START')
            json_end = output.find('JSON_OUTPUT_END')

            if json_start != -1 and json_end != -1 and result.returncode == 0:
                json_text = output[json_start + len('JSON_OUTPUT_START'):json_end].strip()
                analysis_json = json.loads(json_text)

                return JsonResponse({
                    'status': 'success',
                    'analysis': analysis_json,
                    'raw_output': output
                })
        except json.JSONDecodeError as e:
            pass

        # Fallback if JSON extraction failed
        if result.returncode == 0:
            return JsonResponse({
                'status': 'partial_success',
                'message': 'Analysis completed but could not parse JSON',
                'output': output
            })
        else:
            # Command failed or no JSON found
            return JsonResponse({
                'status': 'error',
                'message': 'Analysis failed. Check the console output.',
                'output': output,
                'return_code': result.returncode
            }, status=500)

    except subprocess.TimeoutExpired:
        return JsonResponse({
            'status': 'error',
            'message': 'Analysis timed out after 3 minutes'
        }, status=408)

    except Exception as e:
        return JsonResponse({
            'status': 'error',
            'message': str(e)
        }, status=500)


@csrf_exempt
@require_http_methods(["POST"])
def save_llm_bet(request):
    """
    Save a bet from LLM analysis to the database
    """
    try:
        # Parse JSON data
        import json
        data = json.loads(request.body)

        # Get required fields
        match_str = data.get('match_str', '')
        market = data.get('market', '')
        odds = float(data.get('odds', 0))
        stake_amount = float(data.get('stake_amount', 0))
        competition_code = data.get('competition', 'PL')
        season = int(data.get('season', 2025))
        round_num = data.get('round')

        # Map market name to bet_type
        bet_type_map = {
            # 1X2
            'home win': '1X2_HOME',
            'draw': '1X2_DRAW',
            'away win': '1X2_AWAY',
            # Team specific wins
            'win': '1X2_AWAY',  # Default to away for "[Team] Win"
            # Goals
            'over 2.5 goals': 'OVER_25',
            'over 1.5 goals': 'OVER_15',
            'over 0.5 goals': 'OVER_05',
            'under 2.5 goals': 'UNDER_25',
            'under 1.5 goals': 'UNDER_15',
            # BTTS
            'btts': 'BTTS_YES',
            'both teams to score': 'BTTS_YES',
            # Corners
            'over 9.5 corners': 'CORNERS_OVER_95',
            'over 10.5 corners': 'CORNERS_OVER_105',
            'over 11.5 corners': 'CORNERS_OVER_115',
        }

        # Try to find bet_type
        market_lower = market.lower()
        bet_type = None

        # Check if it's a team-specific win
        if ' win' in market_lower:
            team_name = market_lower.replace(' win', '').strip()
            # Check if team is in home or away position
            if match_str.lower().startswith(team_name):
                bet_type = '1X2_HOME'
            else:
                bet_type = '1X2_AWAY'
        else:
            # Look up in map
            for key, value in bet_type_map.items():
                if key in market_lower:
                    bet_type = value
                    break

        if not bet_type:
            return JsonResponse({
                'status': 'error',
                'message': f'Unknown market type: {market}. Please map it manually.'
            }, status=400)

        # Find the match in database
        from predictions.models import Competition, Match, Bet, Bankroll

        try:
            competition = Competition.objects.get(code=competition_code)
        except Competition.DoesNotExist:
            return JsonResponse({
                'status': 'error',
                'message': f'Competition {competition_code} not found'
            }, status=404)

        # Extract team names from match_str (e.g., "Manchester City vs Brighton & Hove Albion")
        if ' vs ' in match_str:
            home_team_str, away_team_str = match_str.split(' vs ')
            home_team_str = home_team_str.strip()
            away_team_str = away_team_str.strip()
        else:
            return JsonResponse({
                'status': 'error',
                'message': 'Invalid match string format. Expected "Team A vs Team B"'
            }, status=400)

        # Find match (try to match by team names)
        # Use last word of team name for better matching (e.g., "City" from "Manchester City")
        home_keyword = home_team_str.split()[-1]
        away_keyword = away_team_str.split()[-1]

        match = Match.objects.filter(
            competition=competition,
            season=season,
            home_team__name__icontains=home_keyword,
            away_team__name__icontains=away_keyword,
        ).first()

        if not match:
            return JsonResponse({
                'status': 'error',
                'message': f'Match not found: {match_str} (Season: {season}, Competition: {competition_code})'
            }, status=404)

        # Get or create user (use superuser if not authenticated)
        if request.user.is_authenticated:
            user = request.user
        else:
            from django.contrib.auth.models import User
            user = User.objects.filter(is_superuser=True).first()
            if not user:
                return JsonResponse({
                    'status': 'error',
                    'message': 'No user found. Please login or create a superuser.'
                }, status=401)

        # Get or create bankroll for user
        bankroll, created = Bankroll.objects.get_or_create(
            user=user,
            defaults={
                'starting_balance': 1000.00,
                'current_balance': 1000.00,
            }
        )

        # Create the bet
        bet = Bet.objects.create(
            user=user,
            bankroll=bankroll,
            match=match,
            bet_type=bet_type,
            odds=odds,
            stake=stake_amount,
            source='MANUAL',  # LLM bets are manually selected by user
            bookmaker='LLM Suggested',
            implied_probability=1.0 / odds if odds > 0 else None,
        )

        return JsonResponse({
            'status': 'success',
            'message': f'Bet saved successfully',
            'bet_id': bet.id,
            'match': str(match),
            'bet_type': bet.get_bet_type_display(),
            'odds': float(bet.odds),
            'stake': float(bet.stake),
        })

    except Exception as e:
        import traceback
        traceback.print_exc()
        return JsonResponse({
            'status': 'error',
            'message': str(e)
        }, status=500)

from django.contrib import admin
from django.utils.html import format_html
from import_export import resources, fields
from import_export.admin import ImportExportModelAdmin
from import_export.widgets import ForeignKeyWidget

from .models import (
    Coach, Competition, Team, Match, TeamStats, HeadToHead, Prediction,
    Player, PlayerStats, MatchPlayerStats, ShotEvent, TeamMarketValue, PlayerInjury,
    MatchIncident, MatchInjury, Injury, LLMAnalysis, LLMValueBet,
    ForecastSnapshot, ForecastProbability, ForecastScoreRun,
)


@admin.register(Competition)
class CompetitionAdmin(admin.ModelAdmin):
    list_display = ('name', 'code', 'country', 'current_season', 'api_id')
    list_filter = ('country', 'code')
    search_fields = ('name', 'code', 'country')
    ordering = ('name',)

class TeamResource(resources.ModelResource):

    competition = fields.Field(
        column_name='competition',
        attribute='competition',
        widget=ForeignKeyWidget(Competition, 'code')  # o 'name'
    )

    class Meta:
        model = Team
        import_id_fields = ('api_id',)
        skip_unchanged = True
        report_skipped = True

        fields = (
            'api_id',
            'name',
            'short_name',
            'tla',
            'competition',
            'crest_url',
            'manager'
        )

@admin.register(Team)
class TeamAdmin(ImportExportModelAdmin):
    resource_class = TeamResource
    list_display = ('name', 'short_name', 'tla', 'competition', 'api_id')
    list_filter = ('competition',)
    search_fields = ('name', 'short_name', 'tla')
    ordering = ('name',)
    list_select_related = ('competition',)

class MatchResource(resources.ModelResource):

    competition = fields.Field(
        column_name='competition',
        attribute='competition',
        widget=ForeignKeyWidget(Competition, 'code')  # o 'name'
    )

    home_team = fields.Field(
        column_name='home_team',
        attribute='home_team',
        widget=ForeignKeyWidget(Team, 'short_name')
    )

    away_team = fields.Field(
        column_name='away_team',
        attribute='away_team',
        widget=ForeignKeyWidget(Team, 'short_name')
    )

    class Meta:
        model = Match

        # clave lógica del partido
        import_id_fields = ('api_id',)

        skip_unchanged = True
        report_skipped = True

        fields = (
            'api_id',
            'competition',
            'season',
            'matchday',
            'utc_date',
            'status',

            'home_team',
            'away_team',

            'home_score',
            'away_score',
            'home_score_ht',
            'away_score_ht',

            'shots_home',
            'shots_away',
            'shots_on_target_home',
            'shots_on_target_away',
            'shots_off_target_home',
            'shots_off_target_away',
            'shots_blocked_home',
            'shots_blocked_away',

            'corners_home',
            'corners_away',

            'yellow_cards_home',
            'yellow_cards_away',
            'red_cards_home',
            'red_cards_away',

            'fouls_home',
            'fouls_away',
            'offsides_home',
            'offsides_away',

            'possession_home',
            'possession_away',

            'xg_home',
            'xg_away',

            'attendance',
            'referee',
            'venue',

            'hit_woodwork_home',
            'hit_woodwork_away',
            'free_kicks_conceded_home',
            'free_kicks_conceded_away',
            'booking_points_home',
            'booking_points_away',
        )

@admin.register(Match)
class MatchAdmin(ImportExportModelAdmin):
    resources = MatchResource
    list_display = (
        'get_match_info',
        'competition',
        'season',
        'matchday',
        'utc_date',
        'status',
        'get_score',
        'get_result'
    )
    list_filter = (
        'status',
        'competition',
        'season',
        ('utc_date', admin.DateFieldListFilter),
    )
    search_fields = (
        'home_team__name',
        'away_team__name',
        'referee',
    )
    date_hierarchy = 'utc_date'
    list_select_related = ('home_team', 'away_team', 'competition')
    ordering = ('-utc_date',)

    fieldsets = (
        ('Match Information', {
            'fields': (
                'api_id',
                'competition',
                'season',
                'matchday',
                'utc_date',
                'status'
            )
        }),
        ('Teams', {
            'fields': ('home_team', 'away_team')
        }),
        ('Score', {
            'fields': (
                ('home_score', 'away_score'),
                ('home_score_ht', 'away_score_ht')
            )
        }),
        ('Match Stats', {
            'fields': (
                ('shots_home', 'shots_away'),
                ('shots_on_target_home', 'shots_on_target_away'),
                ('shots_off_target_home', 'shots_off_target_away'),
                ('shots_blocked_home', 'shots_blocked_away'),
                ('corners_home', 'corners_away'),
                ('yellow_cards_home', 'yellow_cards_away'),
                ('red_cards_home', 'red_cards_away'),
                ('fouls_home', 'fouls_away'),
                ('offsides_home', 'offsides_away'),
                ('possession_home', 'possession_away'),
            ),
            'classes': ('collapse',)
        }),
        ('Additional Stats', {
            'fields': (
                'attendance',
                'referee',
                ('hit_woodwork_home', 'hit_woodwork_away'),
                ('free_kicks_conceded_home', 'free_kicks_conceded_away'),
                ('booking_points_home', 'booking_points_away'),
            ),
            'classes': ('collapse',)
        }),
    )

    def get_match_info(self, obj):
        try:
            home = obj.home_team.short_name if obj.home_team else '?'
            away = obj.away_team.short_name if obj.away_team else '?'
            return f"{home} vs {away}"
        except Exception:
            return "Match info unavailable"
    get_match_info.short_description = 'Match'

    def get_score(self, obj):
        if obj.home_score is not None and obj.away_score is not None:
            return format_html(
                '<strong>{} - {}</strong>',
                obj.home_score,
                obj.away_score
            )
        return '-'
    get_score.short_description = 'Score'

    def get_result(self, obj):
        try:
            result = obj.result
            if result == 'H':
                return format_html('<span style="color: green;">Home Win</span>')
            elif result == 'A':
                return format_html('<span style="color: blue;">Away Win</span>')
            elif result == 'D':
                return format_html('<span style="color: orange;">Draw</span>')
            return '-'
        except Exception:
            return '-'
    get_result.short_description = 'Result'


class TeamStatsResource(resources.ModelResource):
    team = fields.Field(
        column_name='team',
        attribute='team',
        widget=ForeignKeyWidget(Team, 'short_name')
    )

    competition = fields.Field(
        column_name='competition',
        attribute='competition',
        widget=ForeignKeyWidget(Competition, 'code')  # o 'name'
    )

    class Meta:
        model = TeamStats
        import_id_fields = ('team', 'competition', 'season')  # evita duplicados
        skip_unchanged = True
        report_skipped = True

        fields = (
            'team',
            'competition',
            'season',
            'calculated_at',
            'manager',
            'matches_played',
            'wins',
            'draws',
            'losses',
            'goals_for',
            'goals_against',
            'home_matches',
            'home_wins',
            'home_draws',
            'home_losses',
            'home_goals_for',
            'home_goals_against',
            'away_matches',
            'away_wins',
            'away_draws',
            'away_losses',
            'away_goals_for',
            'away_goals_against',
            'form_points',
            'form_goals_for',
            'form_goals_against',
            'avg_goals_for',
            'avg_goals_against',
            'clean_sheets',
            'failed_to_score',
            'btts_count',
            'over_25_count',
            'avg_xg_for',
            'avg_xg_against',
            'xg_overperformance',
            'total_xg_for',
            'total_xg_against',
        )


@admin.register(TeamStats)
class TeamStatsAdmin(admin.ModelAdmin):
    resources=TeamStatsResource
    list_display = (
        'team',
        'competition',
        'season',
        'matches_played',
        'get_record',
        'get_points',
        'get_goal_diff',
        'calculated_at'
    )
    list_filter = (
        'competition',
        'season',
        ('calculated_at', admin.DateFieldListFilter),
    )
    search_fields = ('team__name',)
    ordering = ('-season', 'competition', '-matches_played')
    list_select_related = ('team', 'competition')

    fieldsets = (
        ('Basic Info', {
            'fields': ('team', 'competition', 'season', 'calculated_at')
        }),
        ('Overall Stats', {
            'fields': (
                'matches_played',
                ('wins', 'draws', 'losses'),
                ('goals_for', 'goals_against'),
            )
        }),
        ('Home Stats', {
            'fields': (
                'home_matches',
                ('home_wins', 'home_draws', 'home_losses'),
                ('home_goals_for', 'home_goals_against'),
            )
        }),
        ('Away Stats', {
            'fields': (
                'away_matches',
                ('away_wins', 'away_draws', 'away_losses'),
                ('away_goals_for', 'away_goals_against'),
            )
        }),
        ('Form & Advanced Metrics', {
            'fields': (
                ('form_points', 'form_goals_for', 'form_goals_against'),
                ('avg_goals_for', 'avg_goals_against'),
                ('clean_sheets', 'failed_to_score'),
                ('btts_count', 'over_25_count'),
            )
        }),
    )

    readonly_fields = ('calculated_at',)

    def get_record(self, obj):
        return f"{obj.wins}W-{obj.draws}D-{obj.losses}L"
    get_record.short_description = 'W-D-L'

    def get_points(self, obj):
        points = obj.points
        return format_html('<strong>{}</strong>', points)
    get_points.short_description = 'Points'

    def get_goal_diff(self, obj):
        diff = obj.goal_difference
        color = 'green' if diff > 0 else 'red' if diff < 0 else 'gray'
        diff_str = f"{diff:+d}"
        return format_html(
            '<span style="color: {};">{}</span>',
            color,
            diff_str
        )
    get_goal_diff.short_description = 'GD'


@admin.register(HeadToHead)
class HeadToHeadAdmin(admin.ModelAdmin):
    list_display = (
        'get_matchup',
        'total_matches',
        'team1_wins',
        'draws',
        'team2_wins',
        'get_goals',
        'calculated_at'
    )
    search_fields = ('team1__name', 'team2__name')
    list_select_related = ('team1', 'team2')
    ordering = ('-calculated_at',)

    fieldsets = (
        ('Teams', {
            'fields': ('team1', 'team2', 'calculated_at')
        }),
        ('Stats', {
            'fields': (
                'total_matches',
                ('team1_wins', 'draws', 'team2_wins'),
                ('team1_goals', 'team2_goals'),
            )
        }),
        ('Recent Matches', {
            'fields': ('recent_matches',),
            'classes': ('collapse',)
        }),
    )

    readonly_fields = ('calculated_at',)

    def get_matchup(self, obj):
        try:
            team1 = obj.team1.name if obj.team1 else '?'
            team2 = obj.team2.name if obj.team2 else '?'
            return f"{team1} vs {team2}"
        except Exception:
            return "Matchup unavailable"
    get_matchup.short_description = 'Matchup'

    def get_goals(self, obj):
        return f"{obj.team1_goals} - {obj.team2_goals}"
    get_goals.short_description = 'Total Goals'


@admin.register(Coach)
class CoachAdmin(admin.ModelAdmin):
    list_display = ('name', 'team', 'nationality', 'tenure_start_date', 'synced_at')
    search_fields = ('name',)
    list_select_related = ('team',)


@admin.register(Prediction)
class PredictionAdmin(admin.ModelAdmin):
    list_display = (
        'get_match',
        'get_probabilities',
        'get_over_25',
        'get_btts',
        'created_at',
        'model_version'
    )
    list_filter = (
        ('created_at', admin.DateFieldListFilter),
        'model_version',
    )
    search_fields = (
        'match__home_team__name',
        'match__away_team__name',
    )
    date_hierarchy = 'created_at'
    list_select_related = ('match__home_team', 'match__away_team')
    ordering = ('-created_at',)

    fieldsets = (
        ('Match Info', {
            'fields': ('match', 'created_at', 'model_version')
        }),
        ('Result Probabilities', {
            'fields': (
                ('prob_home', 'prob_draw', 'prob_away'),
            )
        }),
        ('Additional Markets', {
            'fields': (
                ('prob_over_25', 'prob_btts'),
                ('prob_over_95_corners', 'prob_over_105_corners'),
                'predicted_corners',
                ('predicted_shots', 'predicted_shots_on_target'),
            )
        }),
    )

    readonly_fields = ('created_at',)

    def get_match(self, obj):
        try:
            home = obj.match.home_team.short_name if obj.match.home_team else '?'
            away = obj.match.away_team.short_name if obj.match.away_team else '?'
            return f"{home} vs {away}"
        except Exception:
            return "Match info unavailable"
    get_match.short_description = 'Match'

    def get_probabilities(self, obj):
        home_pct = f"{obj.prob_home:.1%}"
        draw_pct = f"{obj.prob_draw:.1%}"
        away_pct = f"{obj.prob_away:.1%}"
        return format_html(
            'H: <strong>{}</strong> | D: <strong>{}</strong> | A: <strong>{}</strong>',
            home_pct,
            draw_pct,
            away_pct
        )
    get_probabilities.short_description = '1X2 Probabilities'

    def get_over_25(self, obj):
        if obj.prob_over_25 is not None:
            pct = f"{obj.prob_over_25:.1%}"
            return format_html('<strong>{}</strong>', pct)
        return '-'
    get_over_25.short_description = 'Over 2.5'

    def get_btts(self, obj):
        if obj.prob_btts is not None:
            pct = f"{obj.prob_btts:.1%}"
            return format_html('<strong>{}</strong>', pct)
        return '-'
    get_btts.short_description = 'BTTS'

class PlayerResource(resources.ModelResource):

    team = fields.Field(
        column_name='team',
        attribute='team',
        widget=ForeignKeyWidget(Team, 'short_name')  # FK legible
    )

    class Meta:
        model = Player
        import_id_fields = ('api_id',)  # evita duplicados
        skip_unchanged = True
        report_skipped = True

        fields = (
            'api_id',
            'fbref_id',
            'transfermarkt_id',
            'sofascore_id',
            'name',
            'short_name',
            'nationality',
            'date_of_birth',
            'photo',
            'position',
            'position_detail',
            'height_cm',
            'weight_kg',
            'foot',
            'team',
            'market_value_eur',
            'contract_expires',
        )

@admin.register(Player)
class PlayerAdmin(ImportExportModelAdmin):
    resources = PlayerResource
    list_display = (
        'name',
        'position',
        'team',
        'nationality',
        'date_of_birth',
        'get_market_value',
        'fbref_id',
        'sofascore_id',
        'transfermarkt_id'
    )
    list_filter = (
        'position',
        'team__competition',
        'nationality',
    )
    search_fields = ('name', 'short_name', 'nationality')
    ordering = ('name',)
    list_select_related = ('team',)

    fieldsets = (
        ('Basic Info', {
            'fields': (
                ('name', 'short_name'),
                ('position', 'position_detail'),
                'team'
            )
        }),
        ('Personal', {
            'fields': (
                'nationality',
                'date_of_birth',
                ('height_cm', 'weight_kg'),
                'foot'
            )
        }),
        ('Market Info', {
            'fields': (
                'market_value_eur',
                'contract_expires'
            )
        }),
        ('External IDs', {
            'fields': (
                'api_id',
                'fbref_id',
                'transfermarkt_id',
                'sofascore_id'
            ),
            'classes': ('collapse',)
        }),
        ('Metadata', {
            'fields': (
                'created_at',
                'updated_at'
            ),
            'classes': ('collapse',)
        }),
    )

    readonly_fields = ('created_at', 'updated_at')

    def get_market_value(self, obj):
        if obj.market_value_eur:
            if obj.market_value_eur >= 1000000:
                value = obj.market_value_eur / 1000000
                return format_html('<strong>€{:.1f}M</strong>', value)
            elif obj.market_value_eur >= 1000:
                value = obj.market_value_eur / 1000
                return format_html('€{:.0f}K', value)
            return format_html('€{:,}', obj.market_value_eur)
        return '-'
    get_market_value.short_description = 'Market Value'

class PlayerStatsResource(resources.ModelResource):

    player = fields.Field(
        column_name='player',
        attribute='player',
        widget=ForeignKeyWidget(Player, 'short_name')
    )

    team = fields.Field(
        column_name='team',
        attribute='team',
        widget=ForeignKeyWidget(Team, 'short_name')
    )

    competition = fields.Field(
        column_name='competition',
        attribute='competition',
        widget=ForeignKeyWidget(Competition, 'code')
    )

    class Meta:
        model = PlayerStats
        import_id_fields = ('player', 'team', 'competition', 'season')  # clave única
        skip_unchanged = True
        report_skipped = True

        fields = (
            'player',
            'team',
            'competition',
            'season',
            'matches_played',
            'minutes_played',
            'starts',
            'goals',
            'assists',
            'penalties_scored',
            'penalties_attempted',
            'xg',
            'npxg',
            'xa',
            'shots_total',
            'shots_on_target',
            'shot_accuracy_pct',
            'passes_completed',
            'passes_attempted',
            'pass_completion_pct',
            'progressive_passes',
            'key_passes',
            'tackles',
            'interceptions',
            'blocks',
            'clearances',
            'pressures',
            'yellow_cards',
            'red_cards',
            'fouls_committed',
            'fouls_drawn',
            'aerials_won',
            'aerials_lost',
            'aerial_win_pct',
            'dribbles_completed',
            'dribbles_attempted',
            'dribble_success_pct',
            'saves',
            'save_pct',
            'clean_sheets',
            'goals_conceded',
            'pens_saved',
            'calculated_at',
        )

@admin.register(PlayerStats)
class PlayerStatsAdmin(ImportExportModelAdmin):
    resources=PlayerStatsResource
    list_display = (
        'player',
        'team',
        'competition',
        'season',
        'matches_played',
        # 'get_goals_assists',
        # 'get_xg_xa',
        'calculated_at'
    )
    list_filter = (
        'competition',
        'season',
        'team',
        ('calculated_at', admin.DateFieldListFilter),
    )
    search_fields = ('player__name', 'team__name')
    ordering = ('-season', '-xg')
    list_select_related = ('player', 'team', 'competition')

    fieldsets = (
        ('Basic Info', {
            'fields': ('player', 'team', 'competition', 'season', 'calculated_at')
        }),
        ('Appearances', {
            'fields': (
                ('matches_played', 'minutes_played', 'starts'),
            )
        }),
        ('Goals & Assists', {
            'fields': (
                ('goals', 'assists'),
                ('penalties_scored', 'penalties_attempted'),
                ('xg', 'npxg', 'xa'),
            )
        }),
        ('Shooting', {
            'fields': (
                ('shots_total', 'shots_on_target'),
                'shot_accuracy_pct',
            )
        }),
        ('Passing', {
            'fields': (
                ('passes_completed', 'passes_attempted'),
                'pass_completion_pct',
                ('progressive_passes', 'key_passes'),
            ),
            'classes': ('collapse',)
        }),
        ('Defensive', {
            'fields': (
                ('tackles', 'interceptions'),
                ('blocks', 'clearances'),
                'pressures',
            ),
            'classes': ('collapse',)
        }),
        ('Discipline', {
            'fields': (
                ('yellow_cards', 'red_cards'),
                ('fouls_committed', 'fouls_drawn'),
            ),
            'classes': ('collapse',)
        }),
        ('Aerial Duels', {
            'fields': (
                ('aerials_won', 'aerials_lost'),
                'aerial_win_pct',
            ),
            'classes': ('collapse',)
        }),
        ('Dribbling', {
            'fields': (
                ('dribbles_completed', 'dribbles_attempted'),
                'dribble_success_pct',
            ),
            'classes': ('collapse',)
        }),
        ('Goalkeeper Stats', {
            'fields': (
                ('saves', 'save_pct'),
                ('clean_sheets', 'goals_conceded'),
                'pens_saved',
            ),
            'classes': ('collapse',)
        }),
    )

    readonly_fields = ('calculated_at',)

    def get_goals_assists(self, obj):
        return f"{obj.goals}G / {obj.assists}A"
    get_goals_assists.short_description = 'G/A'

    def get_xg_xa(self, obj):
        return format_html(
            'xG: <strong>{:.1f}</strong> | xA: <strong>{:.1f}</strong>',
            obj.xg,
            obj.xa
        )
    get_xg_xa.short_description = 'xG/xA'

class MatchPlayerStatsResource(resources.ModelResource):

    match = fields.Field(
        column_name='match',
        attribute='match',
        widget=ForeignKeyWidget(Match, 'api_id')  # asume que api_id identifica cada match
    )

    player = fields.Field(
        column_name='player',
        attribute='player',
        widget=ForeignKeyWidget(Player, 'short_name')
    )

    team = fields.Field(
        column_name='team',
        attribute='team',
        widget=ForeignKeyWidget(Team, 'short_name')
    )

    class Meta:
        model = MatchPlayerStats
        import_id_fields = ('match', 'player')  # clave única
        skip_unchanged = True
        report_skipped = True
        fields = (
            'match', 'player', 'team', 'started', 'substitute', 'minutes_played', 'position', 'shirt_number',
            'goals', 'assists', 'rating', 'xg', 'xa',
            'shots', 'shots_on_target', 'shots_off_target', 'shots_blocked', 'big_chances_missed',
            'passes_completed', 'passes_attempted', 'key_passes', 'accurate_crosses', 'total_crosses', 'big_chances_created',
            'tackles', 'tackles_won', 'interceptions', 'clearances', 'blocked_shots',
            'duels_won', 'duels_lost', 'aerials_won', 'aerials_lost',
            'dribbles_successful', 'dribbles_attempted', 'was_fouled',
            'fouls_committed', 'yellow_card', 'red_card',
            'touches', 'dispossessed', 'offsides',
            'saves', 'saves_inside_box', 'punches', 'runs_out', 'successful_runs_out', 'high_claims'
        )

@admin.register(MatchPlayerStats)
class MatchPlayerStatsAdmin(ImportExportModelAdmin):
    resource_class = MatchPlayerStatsResource
    list_display = (
        'player',
        'get_match',
        'team',
        'position',
        'started',
        'minutes_played',
        'get_goals_assists',
        'rating',
        'get_cards'
    )
    list_filter = (
        'team',
        'position',
        'started',
        'yellow_card',
        'red_card',
        ('match__utc_date', admin.DateFieldListFilter),
    )
    search_fields = ('player__name', 'match__home_team__name', 'match__away_team__name')
    ordering = ('-match__utc_date',)
    list_select_related = ('player', 'match__home_team', 'match__away_team', 'team')

    fieldsets = (
        ('Match Info', {
            'fields': ('match', 'player', 'team', 'position')
        }),
        ('Appearance', {
            'fields': (
                ('started', 'minutes_played'),
            )
        }),
        ('Performance', {
            'fields': (
                ('goals', 'assists'),
                'xg',
                'rating',
            )
        }),
        ('Stats', {
            'fields': (
                ('shots', 'shots_on_target'),
                ('passes_completed', 'passes_attempted'),
                ('tackles', 'interceptions'),
            )
        }),
        ('Cards', {
            'fields': (
                ('yellow_card', 'red_card'),
            )
        }),
    )

    def get_match(self, obj):
        try:
            home = obj.match.home_team.short_name if obj.match.home_team else '?'
            away = obj.match.away_team.short_name if obj.match.away_team else '?'
            return f"{home} vs {away}"
        except Exception:
            return "Match info unavailable"
    get_match.short_description = 'Match'

    def get_goals_assists(self, obj):
        return f"{obj.goals}G / {obj.assists}A"
    get_goals_assists.short_description = 'G/A'

    def get_cards(self, obj):
        cards = []
        if obj.yellow_card:
            cards.append('<span style="color: orange;">●</span>')
        if obj.red_card:
            cards.append('<span style="color: red;">●</span>')
        return format_html(' '.join(cards)) if cards else '-'
    get_cards.short_description = 'Cards'


@admin.register(ShotEvent)
class ShotEventAdmin(admin.ModelAdmin):
    list_display = (
        'get_match',
        'team',
        'player',
        'minute',
        'result',
        'get_xg',
        'get_location',
        'body_part',
        'situation'
    )
    list_filter = (
        'result',
        'body_part',
        'situation',
        'team',
        ('match__utc_date', admin.DateFieldListFilter),
    )
    search_fields = (
        'player__name',
        'match__home_team__name',
        'match__away_team__name'
    )
    ordering = ('-match__utc_date', 'minute')
    list_select_related = ('match__home_team', 'match__away_team', 'player', 'team', 'assisted_by')

    fieldsets = (
        ('Match Info', {
            'fields': ('match', 'team', 'player', 'minute')
        }),
        ('Shot Details', {
            'fields': (
                'result',
                'xg',
                'body_part',
                'situation',
            )
        }),
        ('Location', {
            'fields': (
                ('x', 'y'),
            )
        }),
        ('Assist', {
            'fields': ('assisted_by',)
        }),
    )

    def get_match(self, obj):
        try:
            home = obj.match.home_team.short_name if obj.match.home_team else '?'
            away = obj.match.away_team.short_name if obj.match.away_team else '?'
            date = obj.match.utc_date.strftime('%Y-%m-%d')
            return f"{home} vs {away} ({date})"
        except Exception:
            return "Match info unavailable"
    get_match.short_description = 'Match'

    def get_xg(self, obj):
        color = 'green' if obj.xg >= 0.3 else 'orange' if obj.xg >= 0.15 else 'gray'
        return format_html(
            '<span style="color: {};">{:.2f}</span>',
            color,
            obj.xg
        )
    get_xg.short_description = 'xG'

    def get_location(self, obj):
        return f"({obj.x:.0f}, {obj.y:.0f})"
    get_location.short_description = 'Coordinates'


@admin.register(TeamMarketValue)
class TeamMarketValueAdmin(admin.ModelAdmin):
    list_display = (
        'team',
        'competition',
        'season',
        'get_total_value',
        'get_avg_value',
        'squad_size',
        'avg_age',
        'get_net_transfer',
        'scraped_at'
    )
    list_filter = (
        'competition',
        'season',
        ('scraped_at', admin.DateFieldListFilter),
    )
    search_fields = ('team__name',)
    ordering = ('-season', '-total_market_value_eur')
    list_select_related = ('team', 'competition')

    fieldsets = (
        ('Basic Info', {
            'fields': ('team', 'competition', 'season', 'scraped_at')
        }),
        ('Market Value', {
            'fields': (
                'total_market_value_eur',
                'avg_player_value_eur',
            )
        }),
        ('Squad Composition', {
            'fields': (
                ('squad_size', 'avg_age'),
                'foreigners_count',
            )
        }),
        ('Transfer Activity', {
            'fields': (
                'transfer_income_eur',
                'transfer_expenditure_eur',
                'net_transfer_eur',
            )
        }),
    )

    readonly_fields = ('scraped_at',)

    def get_total_value(self, obj):
        if obj.total_market_value_eur:
            value = obj.total_market_value_eur / 1000000
            return format_html('<strong>€{:.1f}M</strong>', value)
        return '-'
    get_total_value.short_description = 'Total Value'

    def get_avg_value(self, obj):
        if obj.avg_player_value_eur:
            if obj.avg_player_value_eur >= 1000000:
                value = obj.avg_player_value_eur / 1000000
                return format_html('€{:.2f}M', value)
            elif obj.avg_player_value_eur >= 1000:
                value = obj.avg_player_value_eur / 1000
                return format_html('€{:.0f}K', value)
            return format_html('€{:,}', obj.avg_player_value_eur)
        return '-'
    get_avg_value.short_description = 'Avg Value'

    def get_net_transfer(self, obj):
        if obj.net_transfer_eur is not None:
            value = obj.net_transfer_eur / 1000000
            color = 'green' if value < 0 else 'red' if value > 0 else 'gray'
            sign = '' if value < 0 else '+'
            return format_html(
                '<span style="color: {};">{}{:.1f}M</span>',
                color,
                sign,
                value
            )
        return '-'
    get_net_transfer.short_description = 'Net Transfer'


@admin.register(PlayerInjury)
class PlayerInjuryAdmin(admin.ModelAdmin):
    list_display = (
        'player',
        'status',
        'injury_type',
        'injury_date',
        'expected_return_date',
        'matches_missed',
        'get_duration'
    )
    list_filter = (
        'status',
        ('injury_date', admin.DateFieldListFilter),
        ('expected_return_date', admin.DateFieldListFilter),
    )
    search_fields = ('player__name', 'injury_type')
    ordering = ('-injury_date',)
    list_select_related = ('player',)

    fieldsets = (
        ('Player', {
            'fields': ('player',)
        }),
        ('Injury Details', {
            'fields': (
                'injury_type',
                'status',
            )
        }),
        ('Timeline', {
            'fields': (
                'injury_date',
                'expected_return_date',
                'actual_return_date',
            )
        }),
        ('Impact', {
            'fields': ('matches_missed',)
        }),
    )

    def get_duration(self, obj):
        if obj.injury_date and obj.expected_return_date:
            duration = (obj.expected_return_date - obj.injury_date).days
            return f"{duration} days"
        elif obj.injury_date and obj.actual_return_date:
            duration = (obj.actual_return_date - obj.injury_date).days
            return format_html('<strong>{} days (actual)</strong>', duration)
        return '-'
    get_duration.short_description = 'Duration'

class MatchIncidentResource(resources.ModelResource):

    match = fields.Field(
        column_name='match',
        attribute='match',
        widget=ForeignKeyWidget(Match, 'api_id')
    )

    player = fields.Field(
        column_name='player',
        attribute='player',
        widget=ForeignKeyWidget(Player, 'short_name')
    )

    team = fields.Field(
        column_name='team',
        attribute='team',
        widget=ForeignKeyWidget(Team, 'short_name')
    )

    assist_player = fields.Field(
        column_name='assist_player',
        attribute='assist_player',
        widget=ForeignKeyWidget(Player, 'short_name')
    )

    player_in = fields.Field(
        column_name='player_in',
        attribute='player_in',
        widget=ForeignKeyWidget(Player, 'short_name')
    )

    player_out = fields.Field(
        column_name='player_out',
        attribute='player_out',
        widget=ForeignKeyWidget(Player, 'short_name')
    )

    class Meta:
        model = MatchIncident
        import_id_fields = ('match', 'time', 'incident_type', 'player')  # opción para minimizar duplicados
        skip_unchanged = True
        report_skipped = True

        fields = (
            'match', 'player', 'team', 'incident_type', 'time', 'time_added',
            'score_home', 'score_away', 'assist_player', 'player_in', 'player_out',
            'is_home', 'description'
        )
@admin.register(MatchIncident)
class MatchIncidentAdmin(ImportExportModelAdmin):
    resources = MatchIncidentResource
    list_display = (
        'get_match',
        'get_time',
        'incident_type',
        'player',
        'team',
        'get_score',
        'is_home'
    )
    list_filter = (
        'incident_type',
        'is_home',
        ('match__utc_date', admin.DateFieldListFilter),
    )
    search_fields = (
        'player__name',
        'match__home_team__name',
        'match__away_team__name',
        'description'
    )
    ordering = ('-match__utc_date', 'time')
    list_select_related = ('match__home_team', 'match__away_team', 'player', 'team')

    fieldsets = (
        ('Match Info', {
            'fields': ('match', 'team', 'is_home')
        }),
        ('Incident Details', {
            'fields': (
                'incident_type',
                ('time', 'time_added'),
                'description',
            )
        }),
        ('Players Involved', {
            'fields': (
                'player',
                'assist_player',
                ('player_in', 'player_out'),
            )
        }),
        ('Score After Incident', {
            'fields': (
                ('score_home', 'score_away'),
            )
        }),
    )

    def get_match(self, obj):
        try:
            home = obj.match.home_team.short_name if obj.match.home_team else '?'
            away = obj.match.away_team.short_name if obj.match.away_team else '?'
            return f"{home} vs {away}"
        except Exception:
            return "Match info unavailable"
    get_match.short_description = 'Match'

    def get_time(self, obj):
        if obj.time_added:
            return format_html("<strong>{}'</strong> +{}", obj.time, obj.time_added)
        return format_html("<strong>{}'</strong>", obj.time)
    get_time.short_description = 'Time'

    def get_score(self, obj):
        if obj.score_home is not None and obj.score_away is not None:
            return f"{obj.score_home}-{obj.score_away}"
        return '-'
    get_score.short_description = 'Score After'


@admin.register(MatchInjury)
class MatchInjuryAdmin(admin.ModelAdmin):
    list_display = ('match', 'player_name', 'team', 'injury_type', 'reason')
    list_filter = (
        'injury_type',
        ('match__utc_date', admin.DateFieldListFilter),
    )
    search_fields = (
        'player_name',
        'player__name',
        'match__home_team__name',
        'match__away_team__name',
        'reason',
    )
    ordering = ('-match__utc_date',)
    list_select_related = ('match__home_team', 'match__away_team', 'player', 'team')


@admin.register(Injury)
class InjuryAdmin(admin.ModelAdmin):
    list_display = (
        'player',
        'team',
        'injury_type',
        'status',
        'severity',
        'start_date',
        'expected_return_date',
        'is_active',
    )
    list_filter = (
        'status',
        'severity',
        'team',
        ('start_date', admin.DateFieldListFilter),
        ('expected_return_date', admin.DateFieldListFilter),
    )
    search_fields = ('player__name', 'injury_type', 'description')
    ordering = ('-start_date',)
    list_select_related = ('player', 'team')

    fieldsets = (
        ('Player & Team', {
            'fields': ('player', 'team')
        }),
        ('Injury Details', {
            'fields': (
                'injury_type',
                ('status', 'severity'),
                'description',
            )
        }),
        ('Timeline', {
            'fields': (
                'start_date',
                'expected_return_date',
                'actual_return_date',
            )
        }),
        ('Metadata', {
            'fields': (
                'created_at',
                'updated_at'
            ),
            'classes': ('collapse',)
        }),
    )

    readonly_fields = ('created_at', 'updated_at')

@admin.register(ForecastSnapshot)
class ForecastSnapshotAdmin(admin.ModelAdmin):
    """Read-only view of frozen pre-kickoff forecasts (change A). The admin
    IS the day-one UI for accuracy tracking -- without accumulated data,
    an endpoint+frontend would be premature (plan change A)."""
    list_display = ('match', 'engine', 'computed_at', 'minutes_to_kickoff', 'provenance', 'engine_version')
    list_filter = ('engine', 'provenance', ('computed_at', admin.DateFieldListFilter))
    search_fields = ('match__home_team__name', 'match__away_team__name')
    ordering = ('-computed_at',)
    list_select_related = ('match__home_team', 'match__away_team')
    readonly_fields = (
        'match', 'engine', 'computed_at', 'minutes_to_kickoff', 'provenance',
        'engine_version', 'source_prediction', 'context',
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ForecastProbability)
class ForecastProbabilityAdmin(admin.ModelAdmin):
    list_display = ('snapshot', 'market_key', 'line', 'selection', 'probability', 'outcome', 'resolution_status')
    list_filter = ('market_key', 'resolution_status')
    readonly_fields = ('snapshot', 'market_key', 'line', 'selection', 'probability', 'outcome', 'resolution_status', 'resolved_at')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ForecastScoreRun)
class ForecastScoreRunAdmin(admin.ModelAdmin):
    list_display = ('competition', 'engine', 'market_key', 'line', 'window_start', 'window_end', 'sample_size', 'brier', 'logloss', 'coverage_pct', 'calculated_at')
    list_filter = ('engine', 'market_key', ('calculated_at', admin.DateFieldListFilter))
    readonly_fields = (
        'competition', 'engine', 'market_key', 'line', 'window_start', 'window_end',
        'sample_size', 'brier', 'logloss', 'accuracy', 'mean_probability',
        'mean_outcome', 'coverage_pct', 'calculated_at',
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


'''
PARKED: Betting/Bankroll/LLM Analysis admin — decoupled from the active
process while the data base is being rebuilt (see predictions/migrations/
_parked/ for the corresponding migrations). Not deleted, just disconnected;
re-enable once the analysis layer is being built.
# ============================================================================
# BETTING TRACKING ADMIN
# This file contains admin configuration for Bet and Bankroll models
# To integrate: copy this content to the end of predictions/admin.py
# ============================================================================

from django.contrib import admin
from django.utils.html import format_html
from import_export import resources
from import_export.admin import ImportExportModelAdmin
from predictions.models import Bet, Bankroll


class BetResource(resources.ModelResource):
    """Resource class for Bet import/export"""
    class Meta:
        model = Bet
        import_id_fields = ('id',)
        skip_unchanged = True
        report_skipped = True
        fields = (
            'id', 'user', 'match', 'bet_type', 'status', 'source',
            'stake', 'odds', 'handicap_value', 'bookmaker',
            'model_probability', 'implied_probability', 'edge',
            'kelly_fraction', 'suggested_stake',
            'settled_at', 'notes', 'created_at'
        )


@admin.register(Bet)
class BetAdmin(ImportExportModelAdmin):
    """Admin for Bet model with import/export and color-coded displays"""
    resource_class = BetResource

    list_display = (
        'get_user', 'get_match', 'bet_type', 'status',
        'get_stake', 'get_odds', 'get_profit', 'get_edge',
        'source', 'created_at'
    )

    list_filter = (
        'status',
        'bet_type',
        'source',
        'match__competition',
        ('created_at', admin.DateFieldListFilter),
        ('settled_at', admin.DateFieldListFilter),
    )

    search_fields = (
        'user__username',
        'match__home_team__name',
        'match__away_team__name',
        'notes',
    )

    ordering = ('-created_at',)

    list_select_related = (
        'user',
        'match__home_team',
        'match__away_team',
        'match__competition',
        'bankroll',
        'prediction'
    )

    fieldsets = (
        ('User & Match', {
            'fields': ('user', 'bankroll', 'match', 'prediction')
        }),
        ('Bet Details', {
            'fields': (
                'bet_type',
                'status',
                'source',
                ('stake', 'odds'),
                'handicap_value',
                'bookmaker'
            )
        }),
        ('Model Analysis', {
            'fields': (
                ('model_probability', 'implied_probability', 'edge'),
                ('kelly_fraction', 'suggested_stake')
            ),
            'classes': ('collapse',)
        }),
        ('Settlement', {
            'fields': ('settled_at', 'notes')
        }),
        ('Metadata', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )

    readonly_fields = ('created_at', 'updated_at')

    def get_user(self, obj):
        """Display username"""
        return obj.user.username
    get_user.short_description = 'User'
    get_user.admin_order_field = 'user__username'

    def get_match(self, obj):
        """Display match as Home vs Away"""
        home = obj.match.home_team.short_name or obj.match.home_team.name
        away = obj.match.away_team.short_name or obj.match.away_team.name
        return f"{home} vs {away}"
    get_match.short_description = 'Match'

    def get_stake(self, obj):
        """Display stake with currency symbol"""
        return format_html('€{:.2f}', obj.stake)
    get_stake.short_description = 'Stake'
    get_stake.admin_order_field = 'stake'

    def get_odds(self, obj):
        """Display odds"""
        return format_html('{:.2f}', obj.odds)
    get_odds.short_description = 'Odds'
    get_odds.admin_order_field = 'odds'

    def get_profit(self, obj):
        """Display profit/loss with color coding"""
        profit = obj.profit

        if profit > 0:
            color = 'green'
            symbol = '+'
        elif profit < 0:
            color = 'red'
            symbol = ''
        else:
            color = 'gray'
            symbol = ''

        return format_html(
            '<span style="color: {}; font-weight: bold;">{}{:.2f}</span>',
            color, symbol, profit
        )
    get_profit.short_description = 'Profit'

    def get_edge(self, obj):
        """Display edge with color-coded grade"""
        if obj.edge:
            edge_pct = float(obj.edge) * 100
            grade = obj.bet_grade

            # Color based on grade
            if grade in ['A+', 'A']:
                color = 'green'
            elif grade == 'B':
                color = 'blue'
            elif grade == 'C':
                color = 'orange'
            else:
                color = 'gray'

            return format_html(
                '<span style="color: {};">{:+.2f}% ({})</span>',
                color, edge_pct, grade
            )
        return '-'
    get_edge.short_description = 'Edge'


@admin.register(Bankroll)
class BankrollAdmin(admin.ModelAdmin):
    """Admin for Bankroll model with computed balance displays"""

    list_display = (
        'user',
        'initial_balance',
        'get_current_balance',
        'get_profit_loss',
        'get_roi',
        'currency',
        'updated_at'
    )

    search_fields = ('user__username',)

    ordering = ('-updated_at',)

    fieldsets = (
        ('User', {
            'fields': ('user',)
        }),
        ('Bankroll', {
            'fields': (
                ('initial_balance', 'currency'),
            )
        }),
        ('Metadata', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )

    readonly_fields = ('created_at', 'updated_at')

    def get_current_balance(self, obj):
        """Display current balance"""
        balance = obj.current_balance
        return format_html('€{:.2f}', balance)
    get_current_balance.short_description = 'Current Balance'

    def get_profit_loss(self, obj):
        """Display profit/loss with color coding"""
        pl = obj.profit_loss

        if pl > 0:
            color = 'green'
            symbol = '+'
        elif pl < 0:
            color = 'red'
            symbol = ''
        else:
            color = 'gray'
            symbol = ''

        return format_html(
            '<span style="color: {}; font-weight: bold;">{}{:.2f}</span>',
            color, symbol, pl
        )
    get_profit_loss.short_description = 'Profit/Loss'

    def get_roi(self, obj):
        """Display ROI with color coding"""
        roi = obj.roi

        if roi > 0:
            color = 'green'
        elif roi < 0:
            color = 'red'
        else:
            color = 'gray'

        return format_html(
            '<span style="color: {};">{:+.2f}%</span>',
            color, roi
        )
    get_roi.short_description = 'ROI'


class LLMValueBetInline(admin.TabularInline):
    """Inline para mostrar value bets en el análisis LLM"""
    model = LLMValueBet
    extra = 0
    readonly_fields = ('rank', 'market', 'llm_probability', 'bookmaker_odds', 'edge', 'stake_percentage', 'confidence', 'risk_level')
    fields = ('rank', 'market', 'llm_probability', 'bookmaker_odds', 'edge', 'stake_percentage', 'confidence', 'risk_level')
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(LLMAnalysis)
class LLMAnalysisAdmin(admin.ModelAdmin):
    """Admin para análisis LLM"""
    list_display = (
        'analyzed_at',
        'match',
        'competition',
        'season',
        'matchday',
        'predicted_result',
        'result_confidence',
        'get_corners_pred',
        'get_accuracy',
        'llm_model',
    )
    list_filter = (
        'competition',
        'season',
        'matchday',
        'llm_model',
        'analyzed_at',
    )
    search_fields = (
        'match__home_team__name',
        'match__away_team__name',
    )
    readonly_fields = (
        'analyzed_at',
        'match',
        'competition',
        'full_analysis',
        'get_accuracy',
        'get_corners_accuracy',
    )
    fieldsets = (
        ('Información General', {
            'fields': ('analyzed_at', 'match', 'competition', 'season', 'matchday', 'llm_model', 'temperature')
        }),
        ('Predicción 1X2', {
            'fields': ('prob_home', 'prob_draw', 'prob_away', 'predicted_result', 'result_confidence')
        }),
        ('Goals Full Time', {
            'fields': ('prob_over_25_ft', 'prob_over_15_ft', 'prob_btts', 'expected_score')
        }),
        ('Goals 1st Half', {
            'fields': ('prob_over_05_1h', 'prob_over_15_1h'),
            'classes': ('collapse',)
        }),
        ('Corners', {
            'fields': ('total_corners_prediction', 'prob_over_95_corners', 'prob_over_105_corners', 'prob_over_115_corners'),
        }),
        ('Shots', {
            'fields': ('total_shots_prediction', 'prob_over_225_shots', 'total_sot_prediction', 'prob_over_95_sot'),
            'classes': ('collapse',)
        }),
        ('Factores Críticos', {
            'fields': ('critical_factors', 'injury_impact', 'fatigue_impact', 'value_markets'),
            'classes': ('collapse',)
        }),
        ('Datos Completos', {
            'fields': ('full_analysis', 'odds_snapshot'),
            'classes': ('collapse',)
        }),
        ('Precisión', {
            'fields': ('get_accuracy', 'get_corners_accuracy'),
            'classes': ('collapse',)
        }),
    )
    inlines = [LLMValueBetInline]
    ordering = ('-analyzed_at',)
    date_hierarchy = 'analyzed_at'

    def get_corners_pred(self, obj):
        if obj.total_corners_prediction:
            return f"{obj.total_corners_prediction:.1f}"
        return '-'
    get_corners_pred.short_description = 'Corners Pred'

    def get_accuracy(self, obj):
        accuracy = obj.match_result_accuracy
        if accuracy is None:
            return format_html('<span style="color: gray;">Pendiente</span>')
        elif accuracy:
            return format_html('<span style="color: green; font-weight: bold;">✓ Correcto</span>')
        else:
            return format_html('<span style="color: red;">✗ Incorrecto</span>')
    get_accuracy.short_description = '1X2 Accuracy'

    def get_corners_accuracy(self, obj):
        accuracy = obj.corners_accuracy
        if accuracy is None:
            return format_html('<span style="color: gray;">N/A</span>')

        percentage = accuracy * 100
        if percentage >= 90:
            color = 'green'
        elif percentage >= 70:
            color = 'orange'
        else:
            color = 'red'

        return format_html(
            '<span style="color: {}; font-weight: bold;">{:.1f}%</span>',
            color, percentage
        )
    get_corners_accuracy.short_description = 'Corners Accuracy'


@admin.register(LLMValueBet)
class LLMValueBetAdmin(admin.ModelAdmin):
    """Admin para value bets del LLM"""
    list_display = (
        'rank',
        'analysis',
        'match',
        'market',
        'get_edge',
        'get_stake',
        'confidence',
        'risk_level',
        'result',
        'get_profit_loss',
    )
    list_filter = (
        'risk_level',
        'result',
        'analysis__competition',
        'analysis__season',
    )
    search_fields = (
        'match__home_team__name',
        'match__away_team__name',
        'market',
    )
    readonly_fields = ('analysis', 'match', 'reasoning')
    fieldsets = (
        ('Información', {
            'fields': ('analysis', 'match', 'rank', 'market')
        }),
        ('Probabilidades y Cuotas', {
            'fields': ('llm_probability', 'bookmaker_odds', 'implied_probability', 'edge', 'fair_odds')
        }),
        ('Stake', {
            'fields': ('stake_percentage', 'stake_amount')
        }),
        ('Evaluación', {
            'fields': ('risk_level', 'confidence', 'reasoning')
        }),
        ('Resultado', {
            'fields': ('result', 'profit_loss')
        }),
    )
    ordering = ('analysis', 'rank')

    def get_edge(self, obj):
        edge_pct = obj.edge * 100
        if edge_pct > 10:
            color = 'green'
        elif edge_pct > 5:
            color = 'orange'
        else:
            color = 'gray'

        return format_html(
            '<span style="color: {}; font-weight: bold;">+{:.1f}%</span>',
            color, edge_pct
        )
    get_edge.short_description = 'Edge'

    def get_stake(self, obj):
        return format_html(
            '<span>{:.1f}% (€{:.2f})</span>',
            obj.stake_percentage, obj.stake_amount
        )
    get_stake.short_description = 'Stake'

    def get_profit_loss(self, obj):
        if obj.profit_loss is None:
            return '-'

        color = 'green' if obj.profit_loss > 0 else 'red' if obj.profit_loss < 0 else 'gray'
        return format_html(
            '<span style="color: {}; font-weight: bold;">€{:+.2f}</span>',
            color, obj.profit_loss
        )
    get_profit_loss.short_description = 'P/L'
'''

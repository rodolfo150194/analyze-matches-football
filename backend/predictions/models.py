"""
Modelos Django para el sistema de predicción de fútbol
Migrado desde SQLAlchemy
"""

from django.db import models
from django.utils import timezone


class Competition(models.Model):
    """Competición/Liga"""
    api_id = models.IntegerField(unique=True, null=True, blank=True, db_index=True)
    # API-Football-specific id (apifootball-base-restructure PR3a fix-pass).
    # Distinct from the legacy `api_id` (football-data.org numbering, e.g.
    # PL=17) because API-Football uses a completely different numbering
    # scheme (e.g. PL=39) for the SAME real-world competitions. Mirrors the
    # multi-source-id pattern already used on Player (sofascore_id etc.):
    # nullable, indexed, NOT unique-constrained (soft uniqueness enforced in
    # code via `code`, not the DB, same rationale as Player/Team's non-api_id
    # source fields in design ADR-1).
    api_football_id = models.IntegerField(null=True, blank=True, db_index=True)
    name = models.CharField(max_length=200)
    code = models.CharField(max_length=20, db_index=True)  # PL, BL1, SA, etc.
    country = models.CharField(max_length=100)
    country_code = models.CharField(max_length=10, null=True, blank=True)
    country_flag = models.URLField(max_length=500, null=True, blank=True)
    league_type = models.CharField(max_length=20, null=True, blank=True)
    logo_url = models.URLField(max_length=500, null=True, blank=True)
    current_season = models.IntegerField(null=True, blank=True)

    class Meta:
        db_table = 'competitions'
        verbose_name = 'Competition'
        verbose_name_plural = 'Competitions'

    def __str__(self):
        return f"{self.name} ({self.code})"


class Team(models.Model):
    """Equipo"""
    api_id = models.IntegerField(unique=True, null=True, blank=True, db_index=True)
    sofascore_id = models.IntegerField(unique=True, null=True, blank=True, db_index=True)
    name = models.CharField(max_length=200)
    short_name = models.CharField(max_length=50)
    tla = models.CharField(max_length=10)  # Abreviatura (3 letras)
    crest_url = models.URLField(max_length=500, null=True, blank=True)
    manager = models.CharField(max_length=200, null=True, blank=True, help_text='Current team manager/coach')

    # Home venue (API-Football /teams?id=, roadmap gap #6). Unlike
    # Match.venue (plain name string per match), these are TEAM-level
    # attributes of the team's home stadium -- capacity/surface/city enable
    # a finer home-advantage feature than the name alone. Sourced from the
    # `venue` object nested in a /teams response, NOT from /venues (that
    # endpoint only supports id/name/city/country lookups, no `team` filter
    # -- confirmed against API-Football's docs before writing this).
    venue_api_id = models.IntegerField(null=True, blank=True, db_index=True)
    venue_name = models.CharField(max_length=200, null=True, blank=True)
    venue_address = models.CharField(max_length=300, null=True, blank=True)
    venue_city = models.CharField(max_length=150, null=True, blank=True)
    venue_capacity = models.IntegerField(null=True, blank=True)
    venue_surface = models.CharField(max_length=50, null=True, blank=True)
    venue_image = models.URLField(max_length=500, null=True, blank=True)
    venue_synced_at = models.DateTimeField(null=True, blank=True)

    competition = models.ForeignKey(
        Competition,
        on_delete=models.CASCADE,
        related_name='teams',
        null=True,
        blank=True
    )

    class Meta:
        db_table = 'teams'
        verbose_name = 'Team'
        verbose_name_plural = 'Teams'

    def __str__(self):
        return self.name


class TeamTrend(models.Model):
    """Cached snapshot of a team's current-form trend rates (one row per
    team), read/written by `predictions.api.services.get_or_compute_team_trends`
    and `refresh_team_trends`.

    Only ever represents "as of now" -- it's used exclusively for matches
    that haven't kicked off yet, where "current form" and "form as of that
    match's kickoff" are the same thing. Requests for already-FINISHED
    matches never touch this table; they keep computing live against that
    match's own kickoff time, so a stale or missing row here can't leak
    wrong historical trend data. See `services.compute_trends_for_matches`.
    """
    team = models.OneToOneField(Team, on_delete=models.CASCADE, primary_key=True, related_name='trend')
    markets = models.JSONField(
        help_text="{market_key: {'rate': float|None, 'hits': int|None, 'n': int, 'has_trend': bool}}",
    )
    computed_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'team_trends'
        verbose_name = 'Team Trend'
        verbose_name_plural = 'Team Trends'

    def __str__(self):
        return f"Trend({self.team.name})"


class Match(models.Model):
    """Partido"""
    STATUS_CHOICES = [
        ('SCHEDULED', 'Scheduled'),
        ('FINISHED', 'Finished'),
        ('POSTPONED', 'Postponed'),
        ('CANCELLED', 'Cancelled'),
        ('IN_PLAY', 'In Play'),
    ]

    api_id = models.IntegerField(unique=True, null=True, blank=True, db_index=True)
    sofascore_event_id = models.IntegerField(unique=True, null=True, blank=True, db_index=True)
    stats_synced_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='Timestamp cuando las estadisticas detalladas (stats/eventos/lineups) fueron sincronizadas exitosamente'
    )
    competition = models.ForeignKey(
        Competition,
        on_delete=models.CASCADE,
        related_name='matches'
    )
    season = models.IntegerField(db_index=True)
    matchday = models.IntegerField(null=True, blank=True)

    # Equipos
    home_team = models.ForeignKey(
        Team,
        on_delete=models.CASCADE,
        related_name='home_matches'
    )
    away_team = models.ForeignKey(
        Team,
        on_delete=models.CASCADE,
        related_name='away_matches'
    )

    # Fecha y estado
    utc_date = models.DateTimeField(db_index=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='SCHEDULED')

    # Resultado
    home_score = models.IntegerField(null=True, blank=True)
    away_score = models.IntegerField(null=True, blank=True)
    home_score_ht = models.IntegerField(null=True, blank=True)  # Half-time
    away_score_ht = models.IntegerField(null=True, blank=True)

    # Estadísticas detalladas
    # Tiros
    shots_home = models.IntegerField(null=True, blank=True)
    shots_away = models.IntegerField(null=True, blank=True)
    shots_on_target_home = models.IntegerField(null=True, blank=True)
    shots_on_target_away = models.IntegerField(null=True, blank=True)
    shots_off_target_home = models.IntegerField(null=True, blank=True)
    shots_off_target_away = models.IntegerField(null=True, blank=True)
    shots_blocked_home = models.IntegerField(null=True, blank=True)
    shots_blocked_away = models.IntegerField(null=True, blank=True)

    # Corners
    corners_home = models.IntegerField(null=True, blank=True)
    corners_away = models.IntegerField(null=True, blank=True)

    # Tarjetas
    yellow_cards_home = models.IntegerField(null=True, blank=True)
    yellow_cards_away = models.IntegerField(null=True, blank=True)
    red_cards_home = models.IntegerField(null=True, blank=True)
    red_cards_away = models.IntegerField(null=True, blank=True)

    # Faltas y fueras de juego
    fouls_home = models.IntegerField(null=True, blank=True)
    fouls_away = models.IntegerField(null=True, blank=True)
    offsides_home = models.IntegerField(null=True, blank=True)
    offsides_away = models.IntegerField(null=True, blank=True)

    # Posesión
    possession_home = models.IntegerField(null=True, blank=True)
    possession_away = models.IntegerField(null=True, blank=True)

    # Expected Goals (xG)
    xg_home = models.FloatField(null=True, blank=True, help_text='Expected Goals del equipo local')
    xg_away = models.FloatField(null=True, blank=True, help_text='Expected Goals del equipo visitante')

    # Información del partido
    attendance = models.IntegerField(null=True, blank=True)
    referee = models.CharField(max_length=200, null=True, blank=True)
    venue = models.CharField(max_length=300, null=True, blank=True, help_text='Stadium/venue name')

    # Estadísticas adicionales
    hit_woodwork_home = models.IntegerField(null=True, blank=True)
    hit_woodwork_away = models.IntegerField(null=True, blank=True)
    free_kicks_conceded_home = models.IntegerField(null=True, blank=True)
    free_kicks_conceded_away = models.IntegerField(null=True, blank=True)
    booking_points_home = models.IntegerField(null=True, blank=True)  # 10 = yellow, 25 = red
    booking_points_away = models.IntegerField(null=True, blank=True)

    # Datos avanzados JSON
    momentum_graph = models.JSONField(
        null=True,
        blank=True,
        help_text='Gráfico de momentum minuto a minuto. Format: {graphPoints: [{minute, value}], periodTime, periodCount}'
    )
    shotmap_data = models.JSONField(
        null=True,
        blank=True,
        help_text='Mapa de tiros del partido (posición en el campo)'
    )
    best_players = models.JSONField(
        null=True,
        blank=True,
        help_text='Mejores jugadores del partido (MVP de cada equipo)'
    )
    events_data = models.JSONField(
        null=True,
        blank=True,
        help_text='Eventos del partido (goles, tarjetas, sustituciones) segun API-Football fixtures/events'
    )
    lineups_data = models.JSONField(
        null=True,
        blank=True,
        help_text='Alineaciones de ambos equipos segun API-Football fixtures/lineups'
    )
    players_data = models.JSONField(
        null=True,
        blank=True,
        help_text='Estadisticas de rendimiento por jugador segun API-Football fixtures/players'
    )
    injuries_data = models.JSONField(
        null=True,
        blank=True,
        help_text='Jugadores ausentes por lesion/suspension segun API-Football fixtures/injuries (fixture-scoped, sin ciclo de vida)'
    )
    odds_data = models.JSONField(
        null=True,
        blank=True,
        help_text='Cuotas pre-partido crudas segun API-Football /odds (todos los bookmakers/mercados devueltos, sin normalizar)'
    )
    odds_synced_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='Timestamp cuando odds_data fue sincronizado exitosamente desde API-Football'
    )
    injuries_synced_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='Timestamp cuando injuries_data fue sincronizado exitosamente por run_injuries (solo partidos SCHEDULED, ver sync_apifootball.run_injuries)'
    )

    class Meta:
        db_table = 'matches'
        verbose_name = 'Match'
        verbose_name_plural = 'Matches'
        indexes = [
            models.Index(fields=['competition', 'season', 'home_team', 'away_team']),
            models.Index(fields=['status', 'utc_date']),
        ]

    def __str__(self):
        return f"{self.home_team.name} vs {self.away_team.name} ({self.utc_date.date()})"

    @property
    def result(self):
        """Resultado del partido: H (home win), D (draw), A (away win)"""
        if self.home_score is None or self.away_score is None:
            return None
        if self.home_score > self.away_score:
            return 'H'
        elif self.home_score < self.away_score:
            return 'A'
        else:
            return 'D'

    @property
    def half_time_result(self):
        """Resultado de medio tiempo: H (home win), D (draw), A (away win)"""
        if self.home_score_ht is None or self.away_score_ht is None:
            return None
        if self.home_score_ht > self.away_score_ht:
            return 'H'
        elif self.home_score_ht < self.away_score_ht:
            return 'A'
        else:
            return 'D'

    @property
    def total_goals(self):
        """Total de goles del partido"""
        if self.home_score is None or self.away_score is None:
            return None
        return self.home_score + self.away_score

    @property
    def both_teams_scored(self):
        """BTTS - Both Teams To Score"""
        if self.home_score is None or self.away_score is None:
            return None
        return self.home_score > 0 and self.away_score > 0

    @property
    def xg_total(self):
        """Total xG del partido (home + away)"""
        if self.xg_home is None or self.xg_away is None:
            return None
        return self.xg_home + self.xg_away

    @property
    def xg_difference(self):
        """Diferencia xG (home - away)"""
        if self.xg_home is None or self.xg_away is None:
            return None
        return self.xg_home - self.xg_away

    @property
    def xg_overperformance_home(self):
        """Sobrerendimiento xG del equipo local (goles - xG)"""
        if self.home_score is None or self.xg_home is None:
            return None
        return self.home_score - self.xg_home

    @property
    def xg_overperformance_away(self):
        """Sobrerendimiento xG del equipo visitante (goles - xG)"""
        if self.away_score is None or self.xg_away is None:
            return None
        return self.away_score - self.xg_away


class ApiFootballSyncState(models.Model):
    """
    Checkpoint de sincronización con API-Football, permite reanudar
    sincronizaciones multi-día (rate-limited) sin re-listar fixtures ya
    procesados. Una fila por (competition, season, phase).
    """
    PHASE_CHOICES = [
        ('fixtures', 'Fixtures'),
        ('detail', 'Detail'),
        ('players', 'Players'),
    ]

    # Tri-state (+1) status: distinguishes "never started" from "halted for
    # budget" from "actively running" from "finished". Replaces the original
    # boolean `done` field (never migrated/applied to a real DB, so cheap to
    # fix pre-merge — see verify-report WARNING-1).
    STATUS_NOT_STARTED = 'not_started'
    STATUS_IN_PROGRESS = 'in_progress'
    STATUS_COMPLETED = 'completed'
    STATUS_HALTED_BUDGET = 'halted_budget'
    STATUS_CHOICES = [
        (STATUS_NOT_STARTED, 'Not Started'),
        (STATUS_IN_PROGRESS, 'In Progress'),
        (STATUS_COMPLETED, 'Completed'),
        (STATUS_HALTED_BUDGET, 'Halted (Budget Exhausted)'),
    ]

    competition = models.ForeignKey(
        Competition,
        on_delete=models.CASCADE,
        related_name='sync_states'
    )
    season = models.IntegerField(db_index=True)
    phase = models.CharField(max_length=20, choices=PHASE_CHOICES)

    # Cursor: highest API-Football fixture id whose detail (stats/events/
    # lineups) is fully persisted; used to resume the 'detail' phase.
    last_fixture_id = models.IntegerField(null=True, blank=True)

    # Progress counters
    total_fixtures = models.IntegerField(null=True, blank=True)
    processed_fixtures = models.IntegerField(default=0)

    # Set False when /leagues reports the season lacks
    # fixtures.statistics_fixtures coverage; detail phase then skips stat
    # fetches for that season (still imports fixtures/scores).
    coverage_ok = models.BooleanField(default=True)

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_NOT_STARTED,
        db_index=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'apifootball_sync_state'
        verbose_name = 'API-Football Sync State'
        verbose_name_plural = 'API-Football Sync States'
        unique_together = [['competition', 'season', 'phase']]
        indexes = [
            models.Index(fields=['status']),
        ]

    def __str__(self):
        return f"{self.competition.code} {self.season} [{self.phase}] - {self.status}"


class TeamStats(models.Model):
    """Estadísticas calculadas por equipo"""
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name='stats')
    competition = models.ForeignKey(Competition, on_delete=models.CASCADE)
    season = models.IntegerField()
    calculated_at = models.DateTimeField(default=timezone.now)

    # Manager de la temporada
    manager = models.CharField(max_length=200, null=True, blank=True)

    # Estadísticas generales
    matches_played = models.IntegerField(default=0)
    wins = models.IntegerField(default=0)
    draws = models.IntegerField(default=0)
    losses = models.IntegerField(default=0)
    goals_for = models.IntegerField(default=0)
    goals_against = models.IntegerField(default=0)

    # Estadísticas de local
    home_matches = models.IntegerField(default=0)
    home_wins = models.IntegerField(default=0)
    home_draws = models.IntegerField(default=0)
    home_losses = models.IntegerField(default=0)
    home_goals_for = models.IntegerField(default=0)
    home_goals_against = models.IntegerField(default=0)

    # Estadísticas de visitante
    away_matches = models.IntegerField(default=0)
    away_wins = models.IntegerField(default=0)
    away_draws = models.IntegerField(default=0)
    away_losses = models.IntegerField(default=0)
    away_goals_for = models.IntegerField(default=0)
    away_goals_against = models.IntegerField(default=0)

    # Forma reciente
    form_points = models.FloatField(default=0)
    form_goals_for = models.FloatField(default=0)
    form_goals_against = models.FloatField(default=0)

    # Métricas avanzadas
    avg_goals_for = models.FloatField(default=0)
    avg_goals_against = models.FloatField(default=0)
    clean_sheets = models.IntegerField(default=0)
    failed_to_score = models.IntegerField(default=0)
    btts_count = models.IntegerField(default=0)
    over_25_count = models.IntegerField(default=0)

    # Expected Goals (xG) - Métricas
    avg_xg_for = models.FloatField(default=0, help_text='Promedio xG a favor por partido')
    avg_xg_against = models.FloatField(default=0, help_text='Promedio xG en contra por partido')
    xg_overperformance = models.FloatField(default=0, help_text='Goles reales - xG esperado (promedio)')
    total_xg_for = models.FloatField(default=0, help_text='Total xG a favor en la temporada')
    total_xg_against = models.FloatField(default=0, help_text='Total xG en contra en la temporada')

    # Corners - Métricas
    avg_corners_for = models.FloatField(default=0, help_text='Promedio córners a favor por partido')
    avg_corners_against = models.FloatField(default=0, help_text='Promedio córners en contra por partido')
    total_corners_for = models.IntegerField(default=0, help_text='Total córners a favor en la temporada')
    total_corners_against = models.IntegerField(default=0, help_text='Total córners en contra en la temporada')

    class Meta:
        db_table = 'team_stats'
        verbose_name = 'Team Statistics'
        verbose_name_plural = 'Team Statistics'
        unique_together = [['team', 'competition', 'season']]
        indexes = [
            models.Index(fields=['team', 'season']),
        ]

    def __str__(self):
        return f"{self.team.name} - {self.season}"

    @property
    def points(self):
        """Puntos totales"""
        return (self.wins * 3) + self.draws

    @property
    def goal_difference(self):
        """Diferencia de goles"""
        return self.goals_for - self.goals_against


class Standing(models.Model):
    """
    Clasificación oficial de la liga según API-Football (/standings).
    A diferencia de TeamStats (calculado localmente desde los Match
    almacenados), estos valores vienen tal cual los reporta la API: posición
    real en la tabla, forma reciente como string y contexto de la zona
    (Champions League, descenso, etc).
    """
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name='standings')
    competition = models.ForeignKey(Competition, on_delete=models.CASCADE, related_name='standings')
    season = models.IntegerField(db_index=True)

    rank = models.IntegerField(help_text='Posición en la tabla')
    points = models.IntegerField(default=0)
    goals_diff = models.IntegerField(default=0)
    group_name = models.CharField(max_length=100, null=True, blank=True, help_text='Grupo, para fases de grupos (ej: "Group A")')
    form = models.CharField(max_length=10, null=True, blank=True, help_text='Últimos resultados, ej: WWDLW')
    status = models.CharField(max_length=20, null=True, blank=True, help_text='same, up, down')
    description = models.CharField(max_length=200, null=True, blank=True, help_text='Contexto de la posición, ej: "Champions League", "Relegation"')

    # Totales (all)
    played = models.IntegerField(default=0)
    win = models.IntegerField(default=0)
    draw = models.IntegerField(default=0)
    lose = models.IntegerField(default=0)
    goals_for = models.IntegerField(default=0)
    goals_against = models.IntegerField(default=0)

    # Local
    home_played = models.IntegerField(default=0)
    home_win = models.IntegerField(default=0)
    home_draw = models.IntegerField(default=0)
    home_lose = models.IntegerField(default=0)
    home_goals_for = models.IntegerField(default=0)
    home_goals_against = models.IntegerField(default=0)

    # Visitante
    away_played = models.IntegerField(default=0)
    away_win = models.IntegerField(default=0)
    away_draw = models.IntegerField(default=0)
    away_lose = models.IntegerField(default=0)
    away_goals_for = models.IntegerField(default=0)
    away_goals_against = models.IntegerField(default=0)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'standings'
        verbose_name = 'Standing'
        verbose_name_plural = 'Standings'
        unique_together = [['team', 'competition', 'season']]
        indexes = [
            models.Index(fields=['competition', 'season', 'rank']),
        ]

    def __str__(self):
        return f"#{self.rank} {self.team.name} ({self.competition.code} {self.season}) - {self.points}pts"


class Coach(models.Model):
    """Cuerpo técnico según API-Football (/coachs). A diferencia de Standing
    (snapshot completo cada vez), acá se guarda además `tenure_start_date`:
    la fecha de inicio del tramo de carrera ACTIVO (career entry con
    end=None) en el equipo actual -- el dato concreto que habilita una
    futura feature de "new manager bounce" (rebote de rendimiento tras
    cambio de DT, efecto documentado en analítica deportiva). El historial
    de carrera completo se guarda crudo en `career_data` (mismo patrón
    staged que Match.events_data/injuries_data/odds_data: crudo ahora,
    normalización estructurada más adelante si hace falta)."""
    api_id = models.IntegerField(unique=True, db_index=True)
    name = models.CharField(max_length=200)
    nationality = models.CharField(max_length=100, null=True, blank=True)
    birth_date = models.DateField(null=True, blank=True)
    photo = models.URLField(max_length=500, null=True, blank=True)

    team = models.ForeignKey(
        Team, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='coaches',
    )
    tenure_start_date = models.DateField(
        null=True, blank=True,
        help_text='Fecha de inicio en el equipo actual (career entry con end=null)',
    )
    career_data = models.JSONField(
        null=True, blank=True,
        help_text='Historial de carrera crudo de /coachs (campo career[]), sin normalizar',
    )

    synced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'coaches'
        verbose_name = 'Coach'
        verbose_name_plural = 'Coaches'

    def __str__(self):
        team_name = self.team.name if self.team else 'sin equipo'
        return f"{self.name} ({team_name})"


class HeadToHead(models.Model):
    """Historial de enfrentamientos directos"""
    team1 = models.ForeignKey(
        Team,
        on_delete=models.CASCADE,
        related_name='h2h_as_team1'
    )
    team2 = models.ForeignKey(
        Team,
        on_delete=models.CASCADE,
        related_name='h2h_as_team2'
    )
    calculated_at = models.DateTimeField(default=timezone.now)

    total_matches = models.IntegerField(default=0)
    team1_wins = models.IntegerField(default=0)
    team2_wins = models.IntegerField(default=0)
    draws = models.IntegerField(default=0)
    team1_goals = models.IntegerField(default=0)
    team2_goals = models.IntegerField(default=0)

    # JSON con últimos enfrentamientos
    recent_matches = models.TextField(null=True, blank=True)

    class Meta:
        db_table = 'head_to_head'
        verbose_name = 'Head to Head'
        verbose_name_plural = 'Head to Head'
        unique_together = [['team1', 'team2']]
        indexes = [
            models.Index(fields=['team1', 'team2']),
        ]

    def __str__(self):
        return f"{self.team1.name} vs {self.team2.name}"


class EloRating(models.Model):
    """
    Elo ratings para equipos - Sistema dual
    - season=NULL: Elo persistente (global por competición, evoluciona año tras año)
    - season=2024: Elo de temporada específica (se resetea cada año)
    """
    team = models.ForeignKey(
        Team,
        on_delete=models.CASCADE,
        related_name='elo_ratings'
    )
    competition = models.ForeignKey(
        Competition,
        on_delete=models.CASCADE,
        related_name='elo_ratings'
    )
    season = models.IntegerField(
        null=True,
        blank=True,
        db_index=True,
        help_text='NULL para Elo persistente, año para Elo de temporada'
    )

    # Rating actual
    rating = models.FloatField(default=1500.0)

    # Métricas de tracking
    matches_played = models.IntegerField(default=0)
    peak_rating = models.FloatField(default=1500.0)
    lowest_rating = models.FloatField(default=1500.0)

    # Momentum: últimos 5 ratings almacenados como JSON array
    last_5_ratings = models.TextField(default='[]')

    # Metadata
    last_match_date = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'elo_ratings'
        verbose_name = 'Elo Rating'
        verbose_name_plural = 'Elo Ratings'
        unique_together = [['team', 'competition', 'season']]
        indexes = [
            models.Index(fields=['team', 'competition']),
            models.Index(fields=['competition', 'season', '-rating']),
        ]

    def __str__(self):
        season_str = f"Season {self.season}" if self.season else "Persistent"
        return f"{self.team.name} ({self.competition.code}) - {season_str}: {self.rating:.0f}"

    @property
    def elo_momentum(self):
        """
        Calcular momentum Elo desde últimos 5 partidos
        Retorna diferencia entre rating actual y rating hace 5 partidos
        """
        import json
        try:
            ratings = json.loads(self.last_5_ratings)
            if len(ratings) < 2:
                return 0
            return ratings[-1] - ratings[0]
        except (json.JSONDecodeError, IndexError):
            return 0


class PoissonParams(models.Model):
    """
    Parámetros de ataque/defensa para modelos Poisson y Dixon-Coles
    Almacena las fuerzas estimadas de cada equipo por temporada/competición
    """
    team = models.ForeignKey(
        Team,
        on_delete=models.CASCADE,
        related_name='poisson_params'
    )
    competition = models.ForeignKey(
        Competition,
        on_delete=models.CASCADE,
        related_name='poisson_params'
    )
    season = models.IntegerField(db_index=True)

    # Parámetros del modelo Poisson
    attack_strength = models.FloatField(
        default=1.0,
        help_text='Fuerza ofensiva relativa (1.0 = promedio)'
    )
    defense_strength = models.FloatField(
        default=1.0,
        help_text='Fuerza defensiva relativa (1.0 = promedio)'
    )

    # Estadísticas usadas para el cálculo
    matches_played = models.IntegerField(default=0)
    avg_goals_scored = models.FloatField(default=0.0)
    avg_goals_conceded = models.FloatField(default=0.0)

    # Metadata
    calculated_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'poisson_params'
        verbose_name = 'Poisson Parameters'
        verbose_name_plural = 'Poisson Parameters'
        unique_together = [['team', 'competition', 'season']]
        indexes = [
            models.Index(fields=['team', 'competition', 'season']),
            models.Index(fields=['competition', 'season']),
        ]

    def __str__(self):
        return f"{self.team.name} ({self.competition.code} {self.season}): ATT={self.attack_strength:.2f}, DEF={self.defense_strength:.2f}"

    @property
    def offensive_rating(self):
        """Rating ofensivo (attack_strength × 100)"""
        return self.attack_strength * 100

    @property
    def defensive_rating(self):
        """Rating defensivo (menor es mejor, defense_strength × 100)"""
        return self.defense_strength * 100


class TeamMarketRate(models.Model):
    """
    Tasas de ataque/defensa por equipo, mercado y localía (home/away),
    calibradas por `calculate_market_rates` (Fase 2 / market-rates-engine).
    Fila = (team, venue): la fila home guarda attack_rate/defense_rate de
    ese equipo jugando en casa, la fila away las de visitante.
    """
    MARKET_KEY_CHOICES = [
        ('goals', 'Goals'),
        ('corners', 'Corners'),
        ('shots', 'Shots'),
        ('sot', 'Shots on Target'),
        ('cards', 'Cards'),
    ]
    VENUE_CHOICES = [
        ('home', 'Home'),
        ('away', 'Away'),
    ]

    team = models.ForeignKey(
        Team,
        on_delete=models.CASCADE,
        related_name='market_rates'
    )
    competition = models.ForeignKey(
        Competition,
        on_delete=models.CASCADE,
        related_name='market_rates'
    )
    season = models.IntegerField(db_index=True)
    market_key = models.CharField(max_length=32, choices=MARKET_KEY_CHOICES)
    venue = models.CharField(max_length=4, choices=VENUE_CHOICES)

    attack_rate = models.FloatField(default=1.0)
    defense_rate = models.FloatField(default=1.0)
    matches_played = models.IntegerField(default=0)

    calculated_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'team_market_rates'
        verbose_name = 'Team Market Rate'
        verbose_name_plural = 'Team Market Rates'
        unique_together = [['team', 'competition', 'season', 'market_key', 'venue']]
        indexes = [
            models.Index(fields=['team', 'competition', 'season', 'market_key']),
            models.Index(fields=['competition', 'season', 'market_key']),
        ]

    def __str__(self):
        return f"{self.team.name} ({self.competition.code} {self.season} {self.market_key} {self.venue}): ATT={self.attack_rate:.2f}, DEF={self.defense_rate:.2f}"


class MarketDistributionParams(models.Model):
    """
    Sigma/mu_baseline calibrados por competición/temporada para el modelo
    gaussiano por mercado (predictions/ml/gaussian_markets.py). Estilo
    análogo a PoissonParams, pero la clave es el latente
    (goal_diff/goal_total/corners_total/shots_total), no el equipo: sigma es
    una propiedad del mercado, no de un equipo en particular.
    """
    MARKET_KEY_CHOICES = [
        ('goal_diff', 'Goal Difference'),
        ('goal_total', 'Total Goals'),
        ('corners_total', 'Total Corners'),
        ('shots_total', 'Total Shots'),
        ('cards_total', 'Total Cards'),
    ]

    competition = models.ForeignKey(
        Competition,
        on_delete=models.CASCADE,
        related_name='market_distribution_params'
    )
    season = models.IntegerField(
        null=True, blank=True, db_index=True,
        help_text='NULL = fila competition-wide (tier 2 del fallback chain)'
    )
    market_key = models.CharField(max_length=32, choices=MARKET_KEY_CHOICES)

    mu_baseline = models.FloatField(
        help_text='Media del latente observado; fallback de mu cuando no hay PoissonParams'
    )
    sigma = models.FloatField(
        help_text='Desvío estándar RESIDUAL (actual - mu predicho), nunca el sd crudo de la liga'
    )
    correlation = models.FloatField(
        null=True, blank=True,
        help_text='rho empírico home/away goals; solo se calibra en la fila goal_diff (BTTS, design D4)'
    )
    sample_size = models.IntegerField()

    # Metadata
    calculated_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'market_distribution_params'
        verbose_name = 'Market Distribution Params'
        verbose_name_plural = 'Market Distribution Params'
        unique_together = [['competition', 'season', 'market_key']]
        indexes = [
            models.Index(fields=['competition', 'season', 'market_key']),
            models.Index(fields=['competition', 'market_key']),
        ]

    def __str__(self):
        season_str = f"Season {self.season}" if self.season else "All seasons"
        return f"{self.competition.code} {self.market_key} ({season_str}): sigma={self.sigma:.2f}"


class TrendCalibrationParams(models.Model):
    """
    Per-competition(+season) calibrated confidence level for the trend/
    counter-trend badge (G) -- a serving table upserted by `backtest_trends
    --persist --confirm` (design D-5: serving tables upsert, history tables
    append, unlike `MarketCalibrationRun`'s append-only history). Mirrors
    `MarketDistributionParams`'s shape/fallback-tier pattern field-for-field;
    resolved by `predictions.ml.trend_confidence.resolve_trend_confidence`.
    """
    competition = models.ForeignKey(
        Competition,
        on_delete=models.CASCADE,
        related_name='trend_calibration_params'
    )
    season = models.IntegerField(
        null=True, blank=True, db_index=True,
        help_text='NULL = fila competition-wide (tier 2 del fallback chain)'
    )

    confidence_level = models.FloatField(
        help_text='Nivel de confianza calibrado (p.ej. 0.85); z se deriva, nunca se persiste'
    )
    precision = models.FloatField(
        help_text='Precisión del badge a este nivel (hit rate de los fires decidibles)'
    )
    baseline_precision = models.FloatField(
        help_text='Precisión de la comparación naive (mayor tasa pasada), sin CI'
    )
    lift = models.FloatField(help_text='precision - baseline_precision')
    events = models.IntegerField(help_text='Fire events decidibles usados para calibrar')
    matches_evaluated = models.IntegerField(
        help_text='Total de pares partido+mercado evaluados en el sweep'
    )

    # Metadata
    calculated_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'trend_calibration_params'
        verbose_name = 'Trend Calibration Params'
        verbose_name_plural = 'Trend Calibration Params'
        unique_together = [['competition', 'season']]
        indexes = [
            models.Index(fields=['competition', 'season']),
            models.Index(fields=['competition']),
        ]

    def __str__(self):
        season_str = f"Season {self.season}" if self.season else "All seasons"
        return f"{self.competition.code} ({season_str}): confidence={self.confidence_level:.2f}"


class MarketCalibrationRun(models.Model):
    """
    Append-only history of `calibrate_market_params` runs (E) -- unlike
    `MarketDistributionParams`/`TrendCalibrationParams` (serving tables that
    upsert), this table NEVER upserts: every run writes a NEW row, so the
    Brier/log-loss summary already printed to stdout stays queryable and
    auditable over time (design D-4).
    """
    competition = models.ForeignKey(
        Competition,
        on_delete=models.CASCADE,
        related_name='market_calibration_runs'
    )
    season = models.IntegerField(
        null=True, blank=True, db_index=True,
        help_text='NULL cuando la corrida calibró la fila competition-wide (tier 2)'
    )
    market_key = models.CharField(
        max_length=32,
        help_text='Mercado evaluado en el resumen Brier/log-loss (hoy siempre goal_total)'
    )

    line = models.FloatField(
        help_text='Línea over/under usada en la comparación (floor(mu_baseline) + 0.5)'
    )
    sample_size = models.IntegerField(help_text='n de partidos calificados usados en el resumen')
    brier_gaussian = models.FloatField()
    brier_poisson = models.FloatField()
    logloss_gaussian = models.FloatField()
    logloss_poisson = models.FloatField()

    calculated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = 'market_calibration_run'
        verbose_name = 'Market Calibration Run'
        verbose_name_plural = 'Market Calibration Runs'
        indexes = [
            models.Index(fields=['competition', 'season']),
            models.Index(fields=['competition']),
        ]

    def __str__(self):
        season_str = f"Season {self.season}" if self.season else "All seasons"
        return f"{self.competition.code} {self.market_key} ({season_str}) @ {self.calculated_at:%Y-%m-%d %H:%M}"


class ForecastSnapshot(models.Model):
    """
    Frozen pre-kickoff forecast (forecast-accuracy-tracking, change A): one
    row per (match, engine), the wide header of a hybrid wide-header + long-
    detail design. `probabilities` (related name) hold the per-selection
    rows. `context` captures the mu/sigma/rho/params_scope that produced the
    rows plus any frozen odds -- provenance is fixed per snapshot, so it
    lives here instead of repeating ~47 times in the detail rows.

    Semantics: freeze once, first tick inside the lookahead window. The
    `(match, engine)` unique constraint IS the idempotency -- a re-run
    simply skips rows that already exist. `probability` in the detail rows
    is IMMUTABLE; the scorer resolves `outcome` from match facts and never
    touches it (tested).
    """
    ENGINE_CHOICES = [
        ('gaussian', 'Gaussian'),
        ('ensemble', 'Ensemble'),
        ('market', 'Market (de-vigged odds)'),
    ]
    PROVENANCE_CHOICES = [
        ('live', 'Live'),
        ('backfill', 'Backfill'),
    ]

    match = models.ForeignKey(
        Match, on_delete=models.CASCADE, related_name='forecast_snapshots',
    )
    engine = models.CharField(max_length=16, choices=ENGINE_CHOICES)
    computed_at = models.DateTimeField(default=timezone.now)
    minutes_to_kickoff = models.IntegerField(
        help_text='Minutes between this snapshot and kickoff (0..lookahead)',
    )
    provenance = models.CharField(
        max_length=8, choices=PROVENANCE_CHOICES, default='live',
        help_text='live = frozen by the scheduler pre-kickoff; backfill = created by --force/manual runs',
    )
    engine_version = models.CharField(max_length=50, null=True, blank=True)
    source_prediction = models.ForeignKey(
        'Prediction', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='forecast_snapshots',
        help_text='Ensemble provenance: the Prediction row this snapshot copies values from',
    )
    context = models.JSONField(default=dict)

    class Meta:
        db_table = 'forecast_snapshots'
        verbose_name = 'Forecast Snapshot'
        verbose_name_plural = 'Forecast Snapshots'
        constraints = [
            models.UniqueConstraint(
                fields=['match', 'engine'],
                name='uniq_forecast_snapshot_match_engine',
            ),
        ]
        indexes = [
            models.Index(fields=['engine', 'computed_at']),
            models.Index(fields=['match']),
        ]

    def __str__(self):
        return f"{self.engine} snapshot for {self.match} @ {self.computed_at:%Y-%m-%d %H:%M}"


class ForecastProbability(models.Model):
    """
    One frozen probability row (forecast-accuracy-tracking, change A): the
    long detail under a `ForecastSnapshot` header. Long (not wide) because
    the gaussian emits an unbounded cartesian of lines per market -- adding
    a new market or line costs ZERO migrations (the project already paid the
    cost of the wide `Prediction` schema and its corners-line approximations).

    `probability` is INMUTABLE -- the scorer resolves `outcome` from match
    facts and never writes it (spec requirement, tested). `outcome` is
    derived (0/1/None), so recomputing it after a data correction is
    correcting, not falsifying. `resolution_status` distinguishes scored
    from voided (no result / missing stat) rows.
    """
    RESOLUTION_CHOICES = [
        ('pending', 'Pending'),
        ('scored', 'Scored'),
        ('void_no_result', 'Void (no result)'),
        ('void_missing_stat', 'Void (missing stat)'),
    ]

    snapshot = models.ForeignKey(
        ForecastSnapshot, on_delete=models.CASCADE, related_name='probabilities',
    )
    market_key = models.CharField(max_length=32)  # 1x2 | over_under_goals | btts | ...
    line = models.FloatField(null=True, blank=True)  # NULL en 1x2 y btts
    selection = models.CharField(max_length=16)  # home|draw|away|over|under|yes|no
    probability = models.FloatField(help_text='INMUTABLE -- el scorer nunca la toca (testeado)')
    outcome = models.SmallIntegerField(null=True, blank=True)  # 1 hit, 0 miss, NULL void
    resolution_status = models.CharField(
        max_length=20, choices=RESOLUTION_CHOICES, default='pending', db_index=True,
    )
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'forecast_probabilities'
        verbose_name = 'Forecast Probability'
        verbose_name_plural = 'Forecast Probabilities'
        constraints = [
            models.UniqueConstraint(
                fields=['snapshot', 'market_key', 'line', 'selection'],
                name='uniq_forecast_probability_selection',
            ),
        ]
        indexes = [
            models.Index(fields=['resolution_status']),
            models.Index(fields=['market_key', 'resolution_status']),
        ]

    def __str__(self):
        line_str = '' if self.line is None else f' @{self.line}'
        return f"{self.market_key}{line_str} {self.selection}={self.probability:.3f}"


class ForecastScoreRun(models.Model):
    """
    Append-only weekly score summary (forecast-accuracy-tracking, change A).
    Structural clone of `MarketCalibrationRun` (models.py:865-910) -- NEVER
    upserts: every run writes a NEW row so the Brier/log-loss trajectory is
    queryable and auditable over time (design D-4 precedent, reused). One
    row per (run, engine, market_key, competition, window); `competition`
    NULL = cross-competition aggregate. `coverage_pct` is REQUIRED so a
    score built on half the matches (scheduler downtime) is visibly
    suspect -- runs under 0.8 are flagged by consumers, never silently
    trusted (coverage-bias risk).
    """
    competition = models.ForeignKey(
        Competition, on_delete=models.CASCADE, null=True, blank=True,
        related_name='forecast_score_runs',
        help_text='NULL = cross-competition aggregate',
    )
    engine = models.CharField(max_length=16)
    market_key = models.CharField(max_length=32)
    line = models.FloatField(null=True, blank=True)

    window_start = models.DateField()
    window_end = models.DateField()

    sample_size = models.IntegerField(help_text='n de selecciones resueltas usadas')
    brier = models.FloatField(null=True, blank=True)
    logloss = models.FloatField(null=True, blank=True)
    accuracy = models.FloatField(null=True, blank=True)
    mean_probability = models.FloatField(null=True, blank=True)
    mean_outcome = models.FloatField(null=True, blank=True)
    coverage_pct = models.FloatField(
        help_text='Fracción (0-1) de partidos del window con snapshot del motor (riesgo de sesgo de cobertura)',
    )

    calculated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = 'forecast_score_run'
        verbose_name = 'Forecast Score Run'
        verbose_name_plural = 'Forecast Score Runs'
        indexes = [
            models.Index(fields=['engine', 'calculated_at']),
            models.Index(fields=['competition', 'market_key']),
        ]

    def __str__(self):
        comp = self.competition.code if self.competition else 'ALL'
        line_str = '' if self.line is None else f'@{self.line} '
        return f"{comp} {self.engine} {self.market_key}{line_str} {self.window_start}..{self.window_end} brier={self.brier:.4f}"


class Prediction(models.Model):
    """Predicciones realizadas"""
    match = models.ForeignKey(
        Match,
        on_delete=models.CASCADE,
        related_name='predictions'
    )
    created_at = models.DateTimeField(default=timezone.now)

    # Probabilidades predichas
    prob_home = models.FloatField()
    prob_draw = models.FloatField()
    prob_away = models.FloatField()

    # Mercados adicionales
    prob_over_25 = models.FloatField(null=True, blank=True)
    prob_btts = models.FloatField(null=True, blank=True)

    # Corners
    predicted_corners = models.FloatField(null=True, blank=True)
    prob_over_95_corners = models.FloatField(null=True, blank=True)
    prob_over_105_corners = models.FloatField(null=True, blank=True)

    # Tiros
    predicted_shots = models.FloatField(null=True, blank=True)
    predicted_shots_on_target = models.FloatField(null=True, blank=True)

    # Metadata
    model_version = models.CharField(max_length=50, null=True, blank=True)

    class Meta:
        db_table = 'predictions'
        verbose_name = 'Prediction'
        verbose_name_plural = 'Predictions'
        indexes = [
            models.Index(fields=['match', 'created_at']),
        ]

    def __str__(self):
        return f"Prediction for {self.match}"


class Player(models.Model):
    """Jugador individual"""
    # Identifiers (múltiples fuentes)
    api_id = models.IntegerField(unique=True, null=True, blank=True, db_index=True)
    fbref_id = models.CharField(max_length=50, null=True, blank=True, db_index=True)
    transfermarkt_id = models.IntegerField(null=True, blank=True, db_index=True)
    sofascore_id = models.IntegerField(null=True, blank=True, db_index=True)

    # Info básica
    name = models.CharField(max_length=200)
    short_name = models.CharField(max_length=100)
    nationality = models.CharField(max_length=100, null=True, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    photo = models.CharField(max_length=500, null=True, blank=True, help_text='Path to player photo')

    # Posición
    position = models.CharField(max_length=20)  # GK, DF, MF, FW
    position_detail = models.CharField(max_length=50, null=True, blank=True)

    # Físico
    height_cm = models.IntegerField(null=True, blank=True)
    weight_kg = models.IntegerField(null=True, blank=True)
    foot = models.CharField(max_length=10, null=True, blank=True)

    # Equipo actual
    team = models.ForeignKey(Team, on_delete=models.SET_NULL, null=True, related_name='players')

    # Valor de mercado
    market_value_eur = models.IntegerField(null=True, blank=True)
    contract_expires = models.DateField(null=True, blank=True)

    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'players'
        verbose_name = 'Player'
        verbose_name_plural = 'Players'
        indexes = [
            models.Index(fields=['team', 'position']),
            models.Index(fields=['market_value_eur']),
        ]

    def __str__(self):
        return f"{self.name} ({self.position})"


class PlayerStats(models.Model):
    """Estadísticas de jugador por temporada (FBRef)"""
    player = models.ForeignKey(Player, on_delete=models.CASCADE, related_name='season_stats')
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name='player_stats')
    competition = models.ForeignKey(Competition, on_delete=models.CASCADE)
    season = models.IntegerField(db_index=True)

    # Apariencias
    matches_played = models.IntegerField(default=0)
    minutes_played = models.IntegerField(default=0)
    starts = models.IntegerField(default=0)

    # Goles & Asistencias
    goals = models.IntegerField(default=0)
    assists = models.IntegerField(default=0)
    penalties_scored = models.IntegerField(default=0)
    penalties_attempted = models.IntegerField(default=0)

    # Expected Goals
    xg = models.FloatField(default=0)
    npxg = models.FloatField(default=0, help_text='Non-Penalty xG')
    xa = models.FloatField(default=0, help_text='Expected Assists')

    # Tiros
    shots_total = models.IntegerField(default=0)
    shots_on_target = models.IntegerField(default=0)
    shot_accuracy_pct = models.FloatField(default=0)

    # Pases (FBRef)
    passes_completed = models.IntegerField(default=0)
    passes_attempted = models.IntegerField(default=0)
    pass_completion_pct = models.FloatField(default=0)
    progressive_passes = models.IntegerField(default=0)
    key_passes = models.IntegerField(default=0)

    # Defensivo
    tackles = models.IntegerField(default=0)
    interceptions = models.IntegerField(default=0)
    blocks = models.IntegerField(default=0)
    clearances = models.IntegerField(default=0)
    pressures = models.IntegerField(default=0)

    # Disciplina
    yellow_cards = models.IntegerField(default=0)
    red_cards = models.IntegerField(default=0)
    fouls_committed = models.IntegerField(default=0)
    fouls_drawn = models.IntegerField(default=0)

    # Duelos aéreos
    aerials_won = models.IntegerField(default=0)
    aerials_lost = models.IntegerField(default=0)
    aerial_win_pct = models.FloatField(default=0)

    # Regates
    dribbles_completed = models.IntegerField(default=0)
    dribbles_attempted = models.IntegerField(default=0)
    dribble_success_pct = models.FloatField(default=0)

    # Portero (si position=GK)
    saves = models.IntegerField(null=True, blank=True)
    save_pct = models.FloatField(null=True, blank=True)
    clean_sheets = models.IntegerField(null=True, blank=True)
    goals_conceded = models.IntegerField(null=True, blank=True)
    pens_saved = models.IntegerField(null=True, blank=True)

    # Metadata
    calculated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = 'player_stats'
        verbose_name = 'Player Statistics'
        verbose_name_plural = 'Player Statistics'
        unique_together = [['player', 'team', 'competition', 'season']]
        indexes = [
            models.Index(fields=['player', 'season']),
            models.Index(fields=['team', 'season']),
            models.Index(fields=['xg', 'xa']),
        ]

    def __str__(self):
        return f"{self.player.name} - {self.team.short_name} {self.season}"


class MatchPlayerStats(models.Model):
    """Rendimiento de jugador en un partido específico"""
    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name='player_performances')
    player = models.ForeignKey(Player, on_delete=models.CASCADE, related_name='match_stats')
    team = models.ForeignKey(Team, on_delete=models.CASCADE)

    # Apariencia
    started = models.BooleanField(default=False)
    substitute = models.BooleanField(default=False)
    minutes_played = models.IntegerField(default=0)
    position = models.CharField(max_length=20)
    shirt_number = models.IntegerField(null=True, blank=True)

    # Rendimiento
    goals = models.IntegerField(default=0)
    assists = models.IntegerField(default=0)
    rating = models.FloatField(null=True, blank=True, help_text='SofaScore rating (1-10)')

    # xG del partido
    xg = models.FloatField(null=True, blank=True)
    xa = models.FloatField(null=True, blank=True, help_text='Expected Assists')

    # Estadísticas de tiros
    shots = models.IntegerField(default=0)
    shots_on_target = models.IntegerField(default=0)
    shots_off_target = models.IntegerField(default=0)
    shots_blocked = models.IntegerField(default=0)
    big_chances_missed = models.IntegerField(default=0)

    # Estadísticas de pases
    passes_completed = models.IntegerField(default=0)
    passes_attempted = models.IntegerField(default=0)
    key_passes = models.IntegerField(default=0)
    accurate_crosses = models.IntegerField(default=0)
    total_crosses = models.IntegerField(default=0)
    big_chances_created = models.IntegerField(default=0)

    # Estadísticas defensivas
    tackles = models.IntegerField(default=0)
    tackles_won = models.IntegerField(default=0)
    interceptions = models.IntegerField(default=0)
    clearances = models.IntegerField(default=0)
    blocked_shots = models.IntegerField(default=0)

    # Duelos
    duels_won = models.IntegerField(default=0)
    duels_lost = models.IntegerField(default=0)
    aerials_won = models.IntegerField(default=0)
    aerials_lost = models.IntegerField(default=0)
    dribbles_successful = models.IntegerField(default=0)
    dribbles_attempted = models.IntegerField(default=0)
    was_fouled = models.IntegerField(default=0)

    # Disciplina
    fouls_committed = models.IntegerField(default=0)
    yellow_card = models.BooleanField(default=False)
    red_card = models.BooleanField(default=False)

    # Otros
    touches = models.IntegerField(default=0)
    dispossessed = models.IntegerField(default=0)
    offsides = models.IntegerField(default=0)

    # Portero (si aplica)
    saves = models.IntegerField(null=True, blank=True)
    saves_inside_box = models.IntegerField(null=True, blank=True)
    punches = models.IntegerField(null=True, blank=True)
    runs_out = models.IntegerField(null=True, blank=True)
    successful_runs_out = models.IntegerField(null=True, blank=True)
    high_claims = models.IntegerField(null=True, blank=True)

    class Meta:
        db_table = 'match_player_stats'
        verbose_name = 'Match Player Statistics'
        verbose_name_plural = 'Match Player Statistics'
        unique_together = [['match', 'player']]
        indexes = [
            models.Index(fields=['match', 'team']),
            models.Index(fields=['player', 'match']),
            models.Index(fields=['rating']),
        ]

    def __str__(self):
        return f"{self.player.name} - {self.match}"


class ShotEvent(models.Model):
    """Evento de tiro individual con xG (shot maps)"""
    SHOT_RESULT_CHOICES = [
        ('Goal', 'Goal'),
        ('SavedShot', 'Saved'),
        ('MissedShots', 'Missed'),
        ('BlockedShot', 'Blocked'),
        ('ShotOnPost', 'Hit Post'),
    ]

    BODY_PART_CHOICES = [
        ('RightFoot', 'Right Foot'),
        ('LeftFoot', 'Left Foot'),
        ('Head', 'Header'),
        ('Other', 'Other'),
    ]

    SITUATION_CHOICES = [
        ('OpenPlay', 'Open Play'),
        ('SetPiece', 'Set Piece'),
        ('Corner', 'Corner'),
        ('Penalty', 'Penalty'),
        ('FastBreak', 'Counter Attack'),
        ('DirectFreekick', 'Free Kick'),
    ]

    # Relaciones
    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name='shot_events')
    player = models.ForeignKey(Player, on_delete=models.SET_NULL, null=True, related_name='shots')
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name='shot_events')

    # Metadata del tiro
    minute = models.IntegerField()
    result = models.CharField(max_length=20, choices=SHOT_RESULT_CHOICES)

    # Calidad del tiro
    xg = models.FloatField(help_text='Expected Goal value for this shot')

    # Ubicación
    x = models.FloatField(help_text='X coordinate (0-100, pitch length)')
    y = models.FloatField(help_text='Y coordinate (0-100, pitch width)')
    body_part = models.CharField(max_length=20, choices=BODY_PART_CHOICES, null=True, blank=True)
    situation = models.CharField(max_length=20, choices=SITUATION_CHOICES, null=True, blank=True)

    # Asistencia
    assisted_by = models.ForeignKey(
        Player,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assists_given'
    )

    class Meta:
        db_table = 'shot_events'
        verbose_name = 'Shot Event'
        verbose_name_plural = 'Shot Events'
        indexes = [
            models.Index(fields=['match', 'team']),
            models.Index(fields=['player', 'match']),
            models.Index(fields=['xg']),
        ]

    def __str__(self):
        return f"{self.player.name if self.player else 'Unknown'} - {self.result} (xG: {self.xg:.2f})"


class TeamMarketValue(models.Model):
    """Valuación de mercado del plantel (Transfermarkt)"""
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name='market_values')
    competition = models.ForeignKey(Competition, on_delete=models.CASCADE)
    season = models.IntegerField(db_index=True)

    # Valor del plantel
    total_market_value_eur = models.BigIntegerField(help_text='Total squad value in EUR')
    avg_player_value_eur = models.IntegerField(help_text='Average player value in EUR')

    # Composición del plantel
    squad_size = models.IntegerField()
    avg_age = models.FloatField()
    foreigners_count = models.IntegerField()

    # Actividad de traspasos
    transfer_income_eur = models.BigIntegerField(null=True, blank=True)
    transfer_expenditure_eur = models.BigIntegerField(null=True, blank=True)
    net_transfer_eur = models.BigIntegerField(null=True, blank=True)

    # Metadata
    scraped_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = 'team_market_values'
        verbose_name = 'Team Market Value'
        verbose_name_plural = 'Team Market Values'
        unique_together = [['team', 'competition', 'season']]
        indexes = [
            models.Index(fields=['team', 'season']),
            models.Index(fields=['total_market_value_eur']),
        ]

    def __str__(self):
        return f"{self.team.name} - {self.season} (€{self.total_market_value_eur:,})"


class PlayerInjury(models.Model):
    """Lesiones y ausencias de jugadores"""
    INJURY_STATUS_CHOICES = [
        ('Injured', 'Injured'),
        ('Doubtful', 'Doubtful'),
        ('Suspended', 'Suspended'),
        ('Recovered', 'Recovered'),
    ]

    player = models.ForeignKey(Player, on_delete=models.CASCADE, related_name='injuries')

    # Detalles de la lesión
    injury_type = models.CharField(max_length=200, null=True, blank=True)
    status = models.CharField(max_length=20, choices=INJURY_STATUS_CHOICES)

    # Línea de tiempo
    injury_date = models.DateField()
    expected_return_date = models.DateField(null=True, blank=True)
    actual_return_date = models.DateField(null=True, blank=True)

    # Impacto
    matches_missed = models.IntegerField(default=0)

    class Meta:
        db_table = 'player_injuries'
        verbose_name = 'Player Injury'
        verbose_name_plural = 'Player Injuries'
        indexes = [
            models.Index(fields=['player', 'status']),
            models.Index(fields=['injury_date', 'expected_return_date']),
        ]

    def __str__(self):
        return f"{self.player.name} - {self.status} ({self.injury_type or 'Unknown'})"


class MatchIncident(models.Model):
    """Eventos del partido (goles, tarjetas, sustituciones)"""
    INCIDENT_TYPE_CHOICES = [
        ('goal', 'Goal'),
        ('ownGoal', 'Own Goal'),
        ('penalty', 'Penalty'),
        ('missedPenalty', 'Missed Penalty'),
        ('yellowCard', 'Yellow Card'),
        ('redCard', 'Red Card'),
        ('yellowRedCard', 'Second Yellow Card'),
        ('substitution', 'Substitution'),
        ('injuryTime', 'Injury Time'),
        ('var', 'VAR Decision'),
    ]

    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name='incidents')
    player = models.ForeignKey(Player, on_delete=models.SET_NULL, null=True, blank=True, related_name='match_incidents')
    team = models.ForeignKey(Team, on_delete=models.SET_NULL, null=True, blank=True, related_name='incidents')

    # Tipo y momento del incidente
    incident_type = models.CharField(max_length=20, choices=INCIDENT_TYPE_CHOICES)
    time = models.IntegerField(help_text='Minute of the incident')
    time_added = models.IntegerField(null=True, blank=True, help_text='Added time minutes (e.g., 45+2)')

    # Detalles del incidente
    score_home = models.IntegerField(null=True, blank=True, help_text='Home score after this incident')
    score_away = models.IntegerField(null=True, blank=True, help_text='Away score after this incident')
    assist_player = models.ForeignKey(
        Player,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assists_incidents',
        help_text='Player who assisted (for goals)'
    )

    # Para sustituciones
    player_in = models.ForeignKey(
        Player,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='substitutions_in',
        help_text='Player coming in (for substitutions)'
    )
    player_out = models.ForeignKey(
        Player,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='substitutions_out',
        help_text='Player going out (for substitutions)'
    )

    # Información adicional
    is_home = models.BooleanField(default=True, help_text='True if home team incident')
    description = models.TextField(null=True, blank=True)

    class Meta:
        db_table = 'match_incidents'
        verbose_name = 'Match Incident'
        verbose_name_plural = 'Match Incidents'
        ordering = ['match', 'time', 'time_added']
        indexes = [
            models.Index(fields=['match', 'incident_type']),
            models.Index(fields=['player', 'incident_type']),
            models.Index(fields=['match', 'time']),
        ]
        # Note: No unique constraint as multiple incidents can happen at same time
        # (e.g., two yellow cards in same minute). Handled in import logic.

    def __str__(self):
        time_str = f"{self.time}'" if not self.time_added else f"{self.time}+{self.time_added}'"
        player_str = self.player.name if self.player else 'Unknown'
        return f"{self.match} - {time_str} {self.incident_type}: {player_str}"


class MatchInjury(models.Model):
    """
    Jugadores ausentes de un partido puntual por lesion/suspension, segun
    API-Football /injuries?fixture=. A diferencia de Injury (poblado desde
    SofaScore: trackea ciclo de vida con start_date/expected_return_date/
    status), este endpoint es fixture-scoped -- solo dice que un jugador
    no estuvo disponible para ESTE partido y por que, sin fecha de inicio
    ni de retorno esperado. Forzarlo dentro de Injury generaria una fila
    duplicada por cada partido perdido de la misma lesion; por eso vive en
    un modelo propio, con el mismo patron que MatchIncident/MatchPlayerStats
    (uno por match, no un estado continuo por jugador).
    """
    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name='injuries')
    player = models.ForeignKey(
        Player, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='match_injuries',
        help_text='Null si el jugador ausente no matchea ningun Player por api_id'
    )
    team = models.ForeignKey(
        Team, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='match_injuries'
    )

    player_name = models.CharField(
        max_length=200,
        help_text='Nombre del jugador tal como lo reporta la API (fallback cuando player es null)'
    )
    injury_type = models.CharField(
        max_length=50,
        help_text="Tal como lo reporta la API, ej. 'Missing Fixture', 'Questionable'"
    )
    reason = models.CharField(
        max_length=200, null=True, blank=True,
        help_text="Ej. 'Muscle Injury', 'Suspended', 'Illness'"
    )

    class Meta:
        db_table = 'match_injuries'
        verbose_name = 'Match Injury'
        verbose_name_plural = 'Match Injuries'
        unique_together = ('match', 'player_name', 'team')
        indexes = [
            models.Index(fields=['match']),
            models.Index(fields=['player']),
        ]

    def __str__(self):
        return f"{self.match} - {self.player_name} ({self.injury_type})"


class Injury(models.Model):
    """Lesiones de jugadores"""
    INJURY_STATUS_CHOICES = [
        ('injured', 'Injured'),
        ('doubtful', 'Doubtful'),
        ('recovering', 'Recovering'),
        ('fit', 'Fit'),
    ]

    player = models.ForeignKey(Player, on_delete=models.CASCADE, related_name='injury_records')
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name='team_injuries')

    # Detalles de la lesión
    injury_type = models.CharField(max_length=200, help_text='Type of injury (e.g., Hamstring, Ankle, Knee)')
    status = models.CharField(max_length=20, choices=INJURY_STATUS_CHOICES, default='injured')

    # Fechas
    start_date = models.DateField(null=True, blank=True, help_text='Date when injury occurred')
    expected_return_date = models.DateField(null=True, blank=True, help_text='Expected return date')
    actual_return_date = models.DateField(null=True, blank=True, help_text='Actual return date')

    # Información adicional
    description = models.TextField(null=True, blank=True)
    severity = models.CharField(max_length=50, null=True, blank=True, help_text='Minor, Moderate, Severe')

    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'injuries'
        verbose_name = 'Injury'
        verbose_name_plural = 'Injuries'
        ordering = ['-start_date', '-created_at']
        indexes = [
            models.Index(fields=['player', 'status']),
            models.Index(fields=['team', 'status']),
            models.Index(fields=['start_date', 'expected_return_date']),
        ]

    def __str__(self):
        return f"{self.player.name} - {self.injury_type} ({self.status})"

    @property
    def is_active(self):
        """Check if injury is still active"""
        return self.status in ['injured', 'doubtful', 'recovering']


class ImportJob(models.Model):
    """
    Background import job tracking
    Stores metadata, logs, and progress for data imports
    """
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('running', 'Running'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
        ('failed', 'Failed'),
    ]

    # Job metadata
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='pending',
        db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        'auth.User',
        on_delete=models.SET_NULL,
        null=True,
        related_name='import_jobs'
    )

    # Import parameters
    competitions = models.CharField(max_length=200)  # "PL,PD,BL1"
    seasons = models.CharField(max_length=200)  # "2023,2024"
    import_teams = models.BooleanField(default=False)
    import_matches = models.BooleanField(default=False)
    import_players = models.BooleanField(default=False)
    import_standings = models.BooleanField(default=False)
    force = models.BooleanField(default=False)
    dry_run = models.BooleanField(default=False)

    # Results (JSON stored as text)
    result_counts = models.TextField(null=True, blank=True)

    # Job-specific parameters (JSON) — trend calibration stores dates, markets,
    # competitions and the persist flag here (trend-calibration-web change).
    params = models.JSONField(default=dict, blank=True)

    # Logs (append-only)
    logs = models.TextField(default='')

    # Progress tracking
    progress_percentage = models.IntegerField(default=0)
    current_step = models.CharField(max_length=500, default='')

    # Cancellation flag
    cancel_requested = models.BooleanField(default=False, db_index=True)

    # Error tracking
    error_message = models.TextField(null=True, blank=True)

    class Meta:
        db_table = 'import_jobs'
        verbose_name = 'Import Job'
        verbose_name_plural = 'Import Jobs'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', '-created_at']),
        ]

    def __str__(self):
        return f"Import {self.id} - {self.status} - {self.competitions}"

    def append_log(self, message):
        """Thread-safe log appending"""
        from django.db import transaction
        with transaction.atomic():
            # Reload to get latest logs
            job = ImportJob.objects.select_for_update().get(pk=self.pk)
            job.logs += message + '\n'
            job.save(update_fields=['logs'])

    def update_progress(self, percentage, step):
        """Thread-safe progress updating"""
        # Use .update() instead of .save() to avoid stale data issues
        # This is atomic and safe to call from async contexts via sync_to_async
        ImportJob.objects.filter(pk=self.pk).update(
            progress_percentage=percentage,
            current_step=step
        )

    def get_log_lines(self):
        """Return logs as list of lines"""
        return [line for line in self.logs.split('\n') if line.strip()]


# ============================================================================
# BETTING TRACKING MODELS
# ============================================================================

class Bankroll(models.Model):
    """
    User bankroll for bet tracking
    Simple fixed initial balance model - NO deposits/withdrawals tracking
    """
    user = models.OneToOneField(
        'auth.User',
        on_delete=models.CASCADE,
        related_name='bankroll'
    )
    initial_balance = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=1000.00,
        help_text='Starting bankroll (e.g., €1000)'
    )
    currency = models.CharField(
        max_length=3,
        default='EUR',
        help_text='Currency code (EUR, USD, GBP)'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'bankrolls'
        verbose_name = 'Bankroll'
        verbose_name_plural = 'Bankrolls'

    def __str__(self):
        return f"{self.user.username} - {self.currency}{self.initial_balance}"

    @property
    def current_balance(self):
        """Calculate current balance from initial + all bet profits/losses"""
        from django.db.models import Sum, Q, F, Case, When, DecimalField
        from decimal import Decimal

        # Sum all settled bets
        total_profit = self.bets.filter(
            status__in=['WON', 'LOST']
        ).aggregate(
            total=Sum(
                Case(
                    When(status='WON', then=F('stake') * (F('odds') - 1)),
                    When(status='LOST', then=-F('stake')),
                    default=Decimal('0'),
                    output_field=DecimalField()
                )
            )
        )['total'] or Decimal('0')

        return self.initial_balance + total_profit

    @property
    def total_staked(self):
        """Total amount staked across all bets"""
        from django.db.models import Sum
        from decimal import Decimal
        return self.bets.aggregate(Sum('stake'))['stake__sum'] or Decimal('0')

    @property
    def roi(self):
        """Return on Investment percentage"""
        from decimal import Decimal
        if self.total_staked == 0:
            return Decimal('0')
        profit = self.current_balance - self.initial_balance
        return (profit / self.total_staked) * 100

    @property
    def profit_loss(self):
        """Total profit/loss"""
        return self.current_balance - self.initial_balance


class Bet(models.Model):
    """
    Individual bet record
    Supports manual entry, auto-suggestions from get_odds, and backtesting
    """
    BET_TYPE_CHOICES = [
        # Match Result (1X2)
        ('1X2_HOME', 'Home Win'),
        ('1X2_DRAW', 'Draw'),
        ('1X2_AWAY', 'Away Win'),

        # Over/Under Goals
        ('OVER_05', 'Over 0.5 Goals'),
        ('OVER_15', 'Over 1.5 Goals'),
        ('OVER_25', 'Over 2.5 Goals'),
        ('OVER_35', 'Over 3.5 Goals'),
        ('UNDER_05', 'Under 0.5 Goals'),
        ('UNDER_15', 'Under 1.5 Goals'),
        ('UNDER_25', 'Under 2.5 Goals'),
        ('UNDER_35', 'Under 3.5 Goals'),

        # Both Teams to Score
        ('BTTS_YES', 'Both Teams to Score - Yes'),
        ('BTTS_NO', 'Both Teams to Score - No'),

        # Corners
        ('CORNERS_OVER_85', 'Over 8.5 Corners'),
        ('CORNERS_OVER_95', 'Over 9.5 Corners'),
        ('CORNERS_OVER_105', 'Over 10.5 Corners'),
        ('CORNERS_OVER_115', 'Over 11.5 Corners'),
        ('CORNERS_UNDER_85', 'Under 8.5 Corners'),
        ('CORNERS_UNDER_95', 'Under 9.5 Corners'),
        ('CORNERS_UNDER_105', 'Under 10.5 Corners'),

        # Asian Handicap
        ('HANDICAP_HOME', 'Asian Handicap Home'),
        ('HANDICAP_AWAY', 'Asian Handicap Away'),

        # Double Chance
        ('DC_1X', 'Double Chance 1X'),
        ('DC_12', 'Double Chance 12'),
        ('DC_X2', 'Double Chance X2'),
    ]

    BET_STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('WON', 'Won'),
        ('LOST', 'Lost'),
        ('VOID', 'Void'),
        ('PUSH', 'Push'),  # For Asian Handicap half-stake returns
    ]

    BET_SOURCE_CHOICES = [
        ('MANUAL', 'Manual Entry'),
        ('AUTO_SUGGESTED', 'Auto-Suggested from get_odds'),
        ('BACKTEST', 'Backtesting Simulation'),
    ]

    # Foreign Keys
    user = models.ForeignKey(
        'auth.User',
        on_delete=models.CASCADE,
        related_name='bets'
    )
    bankroll = models.ForeignKey(
        Bankroll,
        on_delete=models.CASCADE,
        related_name='bets'
    )
    match = models.ForeignKey(
        Match,
        on_delete=models.CASCADE,
        related_name='bets'
    )
    prediction = models.ForeignKey(
        Prediction,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='bets',
        help_text='Link to ML prediction (if available)'
    )

    # Bet Details
    bet_type = models.CharField(
        max_length=20,
        choices=BET_TYPE_CHOICES,
        db_index=True
    )
    status = models.CharField(
        max_length=10,
        choices=BET_STATUS_CHOICES,
        default='PENDING',
        db_index=True
    )
    source = models.CharField(
        max_length=20,
        choices=BET_SOURCE_CHOICES,
        default='MANUAL',
        db_index=True
    )

    # Financial Details
    stake = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text='Stake amount'
    )
    odds = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        help_text='Decimal odds (e.g., 2.50)'
    )

    # For Asian Handicap
    handicap_value = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        null=True,
        blank=True,
        help_text='Handicap value (e.g., -1.5, +0.5)'
    )

    # Bookmaker Info
    bookmaker = models.CharField(
        max_length=100,
        default='Generic',
        help_text='Bookmaker name (generic if not tracked)'
    )

    # ML Model Context (for analysis)
    model_probability = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        null=True,
        blank=True,
        help_text='ML model predicted probability (0-1)'
    )
    implied_probability = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        null=True,
        blank=True,
        help_text='Implied probability from odds (1/odds)'
    )
    edge = models.DecimalField(
        max_digits=6,
        decimal_places=4,
        null=True,
        blank=True,
        help_text='Model edge (model_prob - implied_prob)'
    )

    # Kelly Criterion
    kelly_fraction = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        default=0.25,
        help_text='Kelly fraction used (0.25 = quarter Kelly)'
    )
    suggested_stake = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text='Kelly criterion suggested stake'
    )

    # Closing Line Value tracking
    closing_odds = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        help_text='Market closing odds for this outcome (for CLV calculation)'
    )

    # Result Details
    settled_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When bet was settled'
    )
    notes = models.TextField(
        blank=True,
        help_text='User notes about this bet'
    )

    # Metadata
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'bets'
        verbose_name = 'Bet'
        verbose_name_plural = 'Bets'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'status']),
            models.Index(fields=['match', 'bet_type']),
            models.Index(fields=['source', 'status']),
            models.Index(fields=['-created_at']),
        ]

    def __str__(self):
        return f"{self.user.username} - {self.match} - {self.get_bet_type_display()} @ {self.odds}"

    @property
    def is_settled(self):
        """Check if bet is settled (WON/LOST/VOID/PUSH)"""
        return self.status in ['WON', 'LOST', 'VOID', 'PUSH']

    @property
    def is_pending(self):
        """Check if bet is still pending"""
        return self.status == 'PENDING'

    @property
    def profit(self):
        """Calculate profit/loss for settled bets"""
        from decimal import Decimal

        if not self.is_settled:
            return Decimal('0')

        if self.status == 'WON':
            return self.stake * (self.odds - 1)
        elif self.status == 'LOST':
            return -self.stake
        elif self.status == 'PUSH':
            return Decimal('0')  # Stake returned
        elif self.status == 'VOID':
            return Decimal('0')  # Stake returned

        return Decimal('0')

    @property
    def roi_individual(self):
        """ROI for this individual bet"""
        from decimal import Decimal
        if self.stake == 0:
            return Decimal('0')
        return (self.profit / self.stake) * 100

    @property
    def potential_return(self):
        """Potential return if bet wins (stake × odds)"""
        return self.stake * self.odds

    @property
    def potential_profit(self):
        """Potential profit if bet wins (return - stake)"""
        return self.potential_return - self.stake

    @property
    def expected_value(self):
        """Expected Value based on model probability"""
        from decimal import Decimal

        if not self.model_probability:
            return None

        win_amount = self.stake * (self.odds - 1)
        lose_amount = self.stake
        ev = (self.model_probability * win_amount) - ((1 - self.model_probability) * lose_amount)

        return ev

    @property
    def bet_grade(self):
        """Grade bet quality based on edge (A+ to F). Thresholds live in
        `predictions.ml.value_bets.grade_for_edge` (single source of truth)."""
        from predictions.ml.value_bets import grade_for_edge

        if not self.edge:
            return 'N/A'

        return grade_for_edge(float(self.edge))

    @property
    def clv(self):
        """
        Closing Line Value (CLV): did we beat the closing line?

        Formula: (taken_odds / closing_odds - 1) * 100
        Positive = we got better odds than the market's final consensus.
        CLV is the single best predictor of long-term betting edge,
        independent of short-term win/loss variance.

        Returns:
            CLV percentage, e.g. 3.5 means +3.5% over closing line.
            None if closing_odds is not set.
        """
        if not self.closing_odds or float(self.closing_odds) <= 0:
            return None
        from predictions.ml.odds_utils import closing_line_value
        return closing_line_value(float(self.odds), float(self.closing_odds))

    def settle(self):
        """
        Auto-settle bet based on match result
        Called after match is finished
        Returns True if settled successfully, False otherwise
        """
        if self.match.status != 'FINISHED':
            return False

        if self.is_settled:
            return True  # Already settled

        # Determine result based on bet type
        result = self._determine_result()

        if result:
            self.status = result
            self.settled_at = timezone.now()
            self.save()
            return True

        return False

    def _determine_result(self):
        """Internal method to determine bet result from match data"""
        match = self.match

        # Check if we have match result
        if match.home_score is None or match.away_score is None:
            return None

        # 1X2 Bets
        if self.bet_type == '1X2_HOME':
            return 'WON' if match.result == 'H' else 'LOST'
        elif self.bet_type == '1X2_DRAW':
            return 'WON' if match.result == 'D' else 'LOST'
        elif self.bet_type == '1X2_AWAY':
            return 'WON' if match.result == 'A' else 'LOST'

        # Over/Under Goals
        total_goals = match.total_goals
        if self.bet_type == 'OVER_05':
            return 'WON' if total_goals > 0.5 else 'LOST'
        elif self.bet_type == 'UNDER_05':
            return 'WON' if total_goals < 0.5 else 'LOST'
        elif self.bet_type == 'OVER_15':
            return 'WON' if total_goals > 1.5 else 'LOST'
        elif self.bet_type == 'UNDER_15':
            return 'WON' if total_goals < 1.5 else 'LOST'
        elif self.bet_type == 'OVER_25':
            return 'WON' if total_goals > 2.5 else 'LOST'
        elif self.bet_type == 'UNDER_25':
            return 'WON' if total_goals < 2.5 else 'LOST'
        elif self.bet_type == 'OVER_35':
            return 'WON' if total_goals > 3.5 else 'LOST'
        elif self.bet_type == 'UNDER_35':
            return 'WON' if total_goals < 3.5 else 'LOST'

        # BTTS
        if self.bet_type == 'BTTS_YES':
            return 'WON' if match.both_teams_scored else 'LOST'
        elif self.bet_type == 'BTTS_NO':
            return 'WON' if not match.both_teams_scored else 'LOST'

        # Corners (if data available)
        if match.corners_home is not None and match.corners_away is not None:
            total_corners = match.corners_home + match.corners_away

            if self.bet_type == 'CORNERS_OVER_85':
                return 'WON' if total_corners > 8.5 else 'LOST'
            elif self.bet_type == 'CORNERS_UNDER_85':
                return 'WON' if total_corners < 8.5 else 'LOST'
            elif self.bet_type == 'CORNERS_OVER_95':
                return 'WON' if total_corners > 9.5 else 'LOST'
            elif self.bet_type == 'CORNERS_UNDER_95':
                return 'WON' if total_corners < 9.5 else 'LOST'
            elif self.bet_type == 'CORNERS_OVER_105':
                return 'WON' if total_corners > 10.5 else 'LOST'
            elif self.bet_type == 'CORNERS_UNDER_105':
                return 'WON' if total_corners < 10.5 else 'LOST'
            elif self.bet_type == 'CORNERS_OVER_115':
                return 'WON' if total_corners > 11.5 else 'LOST'

        # Asian Handicap
        if self.bet_type in ['HANDICAP_HOME', 'HANDICAP_AWAY'] and self.handicap_value:
            from decimal import Decimal
            handicap = self.handicap_value

            if self.bet_type == 'HANDICAP_HOME':
                adjusted_home = Decimal(str(match.home_score)) + handicap
                if adjusted_home > match.away_score:
                    return 'WON'
                elif adjusted_home == match.away_score:
                    return 'PUSH'
                else:
                    return 'LOST'
            else:  # HANDICAP_AWAY
                adjusted_away = Decimal(str(match.away_score)) + handicap
                if adjusted_away > match.home_score:
                    return 'WON'
                elif adjusted_away == match.home_score:
                    return 'PUSH'
                else:
                    return 'LOST'

        # Double Chance
        if self.bet_type == 'DC_1X':
            return 'WON' if match.result in ['H', 'D'] else 'LOST'
        elif self.bet_type == 'DC_12':
            return 'WON' if match.result in ['H', 'A'] else 'LOST'
        elif self.bet_type == 'DC_X2':
            return 'WON' if match.result in ['D', 'A'] else 'LOST'

        return None  # Could not determine


class LLMAnalysis(models.Model):
    """Almacena análisis completos del LLM para consulta histórica"""

    # Relaciones
    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name='llm_analyses')
    competition = models.ForeignKey(Competition, on_delete=models.CASCADE, related_name='llm_analyses')

    # Metadata del análisis
    analyzed_at = models.DateTimeField(auto_now_add=True, db_index=True)
    matchday = models.IntegerField()
    season = models.IntegerField()
    llm_model = models.CharField(max_length=100, default='llama-3.3-70b-versatile')
    temperature = models.FloatField(default=0.2)

    # Análisis completo (JSON)
    full_analysis = models.JSONField(help_text='Análisis completo del LLM en JSON')

    # Predicciones por mercado (para consultas rápidas)
    # 1X2
    prob_home = models.FloatField(null=True, blank=True)
    prob_draw = models.FloatField(null=True, blank=True)
    prob_away = models.FloatField(null=True, blank=True)
    predicted_result = models.CharField(max_length=10, null=True, blank=True)
    result_confidence = models.IntegerField(null=True, blank=True, help_text='1-10')

    # Goals FT
    prob_over_25_ft = models.FloatField(null=True, blank=True)
    prob_over_15_ft = models.FloatField(null=True, blank=True)
    prob_btts = models.FloatField(null=True, blank=True)
    expected_score = models.CharField(max_length=50, null=True, blank=True)

    # Goals 1H
    prob_over_05_1h = models.FloatField(null=True, blank=True)
    prob_over_15_1h = models.FloatField(null=True, blank=True)

    # Corners
    total_corners_prediction = models.FloatField(null=True, blank=True)
    prob_over_95_corners = models.FloatField(null=True, blank=True)
    prob_over_105_corners = models.FloatField(null=True, blank=True)
    prob_over_115_corners = models.FloatField(null=True, blank=True)

    # Shots
    total_shots_prediction = models.FloatField(null=True, blank=True)
    prob_over_225_shots = models.FloatField(null=True, blank=True)
    total_sot_prediction = models.FloatField(null=True, blank=True)
    prob_over_95_sot = models.FloatField(null=True, blank=True)

    # Factores críticos
    critical_factors = models.JSONField(default=list, blank=True)
    injury_impact = models.CharField(max_length=200, null=True, blank=True)
    fatigue_impact = models.CharField(max_length=200, null=True, blank=True)
    value_markets = models.JSONField(default=list, blank=True)

    # Cuotas disponibles en el momento del análisis
    odds_snapshot = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = 'llm_analysis'
        ordering = ['-analyzed_at']
        indexes = [
            models.Index(fields=['competition', 'season', 'matchday']),
            models.Index(fields=['match']),
            models.Index(fields=['analyzed_at']),
        ]
        verbose_name = 'LLM Analysis'
        verbose_name_plural = 'LLM Analyses'

    def __str__(self):
        return f"LLM Analysis: {self.match} - {self.analyzed_at.strftime('%Y-%m-%d %H:%M')}"

    @property
    def match_result_accuracy(self):
        """Calcula precisión de la predicción 1X2 si el partido ya se jugó"""
        if not self.match or self.match.status != 'FINISHED':
            return None

        actual_result = self.match.result
        if not actual_result or not self.predicted_result:
            return None

        # Mapear resultado predicho
        result_map = {
            'Home Win': 'H',
            'Draw': 'D',
            'Away Win': 'A',
            'home': 'H',
            'draw': 'D',
            'away': 'A'
        }

        predicted = result_map.get(self.predicted_result, self.predicted_result)
        return predicted == actual_result

    @property
    def corners_accuracy(self):
        """Calcula precisión de predicción de corners si el partido ya se jugó"""
        if not self.match or self.match.status != 'FINISHED':
            return None

        actual_corners = (self.match.corners_home or 0) + (self.match.corners_away or 0)
        if actual_corners == 0 or not self.total_corners_prediction:
            return None

        # Error absoluto porcentual
        error = abs(actual_corners - self.total_corners_prediction) / actual_corners
        return max(0, 1 - error)  # 1 = perfecto, 0 = muy malo


class LLMValueBet(models.Model):
    """Value bets identificadas por el LLM"""

    analysis = models.ForeignKey(LLMAnalysis, on_delete=models.CASCADE, related_name='value_bets')
    match = models.ForeignKey(Match, on_delete=models.CASCADE, related_name='llm_value_bets')

    # Detalles de la apuesta
    rank = models.IntegerField(help_text='Ranking 1-5')
    market = models.CharField(max_length=100)

    # Probabilidades y cuotas
    llm_probability = models.FloatField()
    bookmaker_odds = models.FloatField()
    implied_probability = models.FloatField()
    edge = models.FloatField(help_text='LLM prob - Implied prob')
    fair_odds = models.FloatField()

    # Stake recomendado
    stake_percentage = models.FloatField(help_text='% of bankroll')
    stake_amount = models.FloatField(help_text='EUR amount')

    # Evaluación
    risk_level = models.CharField(max_length=20, choices=[
        ('Low', 'Low'),
        ('Medium', 'Medium'),
        ('High', 'High'),
    ])
    confidence = models.IntegerField(help_text='1-10')
    reasoning = models.TextField()

    # Resultado (si el partido ya se jugó)
    result = models.CharField(max_length=20, null=True, blank=True, choices=[
        ('won', 'Won'),
        ('lost', 'Lost'),
        ('void', 'Void'),
        ('pending', 'Pending'),
    ])
    profit_loss = models.FloatField(null=True, blank=True)

    class Meta:
        db_table = 'llm_value_bet'
        ordering = ['analysis', 'rank']
        verbose_name = 'LLM Value Bet'
        verbose_name_plural = 'LLM Value Bets'
        indexes = [
            models.Index(fields=['analysis']),
            models.Index(fields=['match']),
            models.Index(fields=['rank']),
        ]

    def __str__(self):
        return f"#{self.rank} {self.match} - {self.market} (Edge: {self.edge:.2%})"

    def calculate_result(self):
        """Calcula el resultado de la apuesta si el partido ya se jugó"""
        if not self.match or self.match.status != 'FINISHED':
            self.result = 'pending'
            return

        # Aquí necesitarías lógica para determinar si ganó basado en el market
        # Por ahora solo marcamos como pendiente
        # TODO: Implementar lógica de resultados por mercado
        pass


# ============================================================================
# BETTING ODDS — separated from Match to keep concerns clean
# ============================================================================

class MatchOdds(models.Model):
    """
    Betting odds for a match — pre-match opening and closing line.

    Separate from Match to keep odds concerns isolated from match facts
    (Clean Architecture: one model, one concern).

    Data source: Football-Data.co.uk CSVs (free, no API key required).
    Updated by import_leagues management command.

    Naming convention:
        - No suffix = pre-match / opening odds
        - _c_ = closing odds (at kickoff — market's final consensus, best for CLV)

    Bookmakers included:
        - pinnacle: Pinnacle Sports (sharpest market, best for de-vig reference)
        - b365: Bet365 (most accessible retail bookmaker)
        - avg / max: market aggregate across all tracked bookmakers
    """
    match = models.OneToOneField(
        Match,
        on_delete=models.CASCADE,
        related_name='matchodds'
    )
    updated_at = models.DateTimeField(auto_now=True)

    # === 1X2 PRE-MATCH ===
    pinnacle_home = models.FloatField(null=True, blank=True, help_text='Pinnacle Home Win odds (pre-match)')
    pinnacle_draw = models.FloatField(null=True, blank=True)
    pinnacle_away = models.FloatField(null=True, blank=True)

    b365_home = models.FloatField(null=True, blank=True, help_text='Bet365 Home Win odds (pre-match)')
    b365_draw = models.FloatField(null=True, blank=True)
    b365_away = models.FloatField(null=True, blank=True)

    avg_home = models.FloatField(null=True, blank=True, help_text='Market average Home Win (pre-match)')
    avg_draw = models.FloatField(null=True, blank=True)
    avg_away = models.FloatField(null=True, blank=True)

    max_home = models.FloatField(null=True, blank=True, help_text='Market max Home Win (pre-match)')
    max_draw = models.FloatField(null=True, blank=True)
    max_away = models.FloatField(null=True, blank=True)

    # === 1X2 CLOSING ===
    pinnacle_c_home = models.FloatField(null=True, blank=True, help_text='Pinnacle closing Home Win')
    pinnacle_c_draw = models.FloatField(null=True, blank=True)
    pinnacle_c_away = models.FloatField(null=True, blank=True)

    b365_c_home = models.FloatField(null=True, blank=True, help_text='Bet365 closing Home Win')
    b365_c_draw = models.FloatField(null=True, blank=True)
    b365_c_away = models.FloatField(null=True, blank=True)

    avg_c_home = models.FloatField(null=True, blank=True, help_text='Market avg closing Home Win')
    avg_c_draw = models.FloatField(null=True, blank=True)
    avg_c_away = models.FloatField(null=True, blank=True)

    max_c_home = models.FloatField(null=True, blank=True, help_text='Market max closing Home Win')
    max_c_draw = models.FloatField(null=True, blank=True)
    max_c_away = models.FloatField(null=True, blank=True)

    # === OVER/UNDER 2.5 PRE-MATCH ===
    b365_over25 = models.FloatField(null=True, blank=True, help_text='Bet365 Over 2.5 odds')
    b365_under25 = models.FloatField(null=True, blank=True)
    pinnacle_over25 = models.FloatField(null=True, blank=True, help_text='Pinnacle Over 2.5 odds')
    pinnacle_under25 = models.FloatField(null=True, blank=True)
    avg_over25 = models.FloatField(null=True, blank=True)
    avg_under25 = models.FloatField(null=True, blank=True)
    max_over25 = models.FloatField(null=True, blank=True)
    max_under25 = models.FloatField(null=True, blank=True)

    # === OVER/UNDER 2.5 CLOSING ===
    pinnacle_c_over25 = models.FloatField(null=True, blank=True, help_text='Pinnacle closing Over 2.5')
    pinnacle_c_under25 = models.FloatField(null=True, blank=True)
    b365_c_over25 = models.FloatField(null=True, blank=True)
    b365_c_under25 = models.FloatField(null=True, blank=True)
    avg_c_over25 = models.FloatField(null=True, blank=True)
    avg_c_under25 = models.FloatField(null=True, blank=True)

    # === ASIAN HANDICAP ===
    ah_line = models.FloatField(null=True, blank=True, help_text='AH line (home perspective, e.g. -0.5)')
    ah_home = models.FloatField(null=True, blank=True, help_text='Market max AH Home odds')
    ah_away = models.FloatField(null=True, blank=True)
    avg_ah_home = models.FloatField(null=True, blank=True)
    avg_ah_away = models.FloatField(null=True, blank=True)
    b365_ah_line = models.FloatField(null=True, blank=True)
    b365_ah_home = models.FloatField(null=True, blank=True)
    b365_ah_away = models.FloatField(null=True, blank=True)

    class Meta:
        db_table = 'match_odds'
        verbose_name = 'Match Odds'
        verbose_name_plural = 'Match Odds'

    def __str__(self):
        return f"Odds: {self.match}"

    @property
    def fair_probs_1x2(self):
        """
        De-vigged 1X2 fair probabilities.

        Preference order (sharpest to broadest):
          1. Closing Pinnacle
          2. Pre-match Pinnacle
          3. Closing market average
          4. Pre-match market average

        Returns:
            dict {'home': float, 'draw': float, 'away': float}, or None if no odds.
        """
        from predictions.ml.odds_utils import devig_proportional

        candidates = [
            (self.pinnacle_c_home, self.pinnacle_c_draw, self.pinnacle_c_away),
            (self.pinnacle_home, self.pinnacle_draw, self.pinnacle_away),
            (self.avg_c_home, self.avg_c_draw, self.avg_c_away),
            (self.avg_home, self.avg_draw, self.avg_away),
        ]
        for h, d, a in candidates:
            if h and d and a:
                probs = devig_proportional([h, d, a])
                return {'home': probs[0], 'draw': probs[1], 'away': probs[2]}
        return None

    def best_1x2(self, side: str):
        """
        Return the best available odds for a 1X2 side (line shopping).

        Args:
            side: 'home', 'draw', or 'away'

        Returns:
            Best decimal odds across tracked bookmakers, or None.
        """
        from predictions.ml.odds_utils import best_odds as _best_odds

        field_map = {
            'home': [self.pinnacle_home, self.b365_home, self.avg_home, self.max_home],
            'draw': [self.pinnacle_draw, self.b365_draw, self.avg_draw, self.max_draw],
            'away': [self.pinnacle_away, self.b365_away, self.avg_away, self.max_away],
        }
        return _best_odds(field_map.get(side, []))

    def fair_prob_ou25(self, over: bool = True):
        """
        De-vigged fair probability for Over/Under 2.5.

        Preference order: closing Pinnacle -> pre-match Pinnacle -> closing avg -> pre-match avg.

        Args:
            over: True for Over 2.5, False for Under 2.5.

        Returns:
            Fair probability (0-1), or None if no odds available.
        """
        from predictions.ml.odds_utils import devig_proportional

        candidates = [
            (self.pinnacle_c_over25, self.pinnacle_c_under25),
            (self.pinnacle_over25, self.pinnacle_under25),
            (self.avg_c_over25, self.avg_c_under25),
            (self.avg_over25, self.avg_under25),
        ]
        for ov, un in candidates:
            if ov and un:
                probs = devig_proportional([ov, un])
                return probs[0] if over else probs[1]
        return None


class MatchOddsApiFootball(models.Model):
    """
    Cuotas pre-partido normalizadas desde API-Football /odds (Match Winner
    + Goals Over/Under 2.5 + Corners Over/Under, bookmakers Bet365 y
    Pinnacle -- mismo naming b365_/pinnacle_ que MatchOdds para poder
    reusar odds_utils sin adaptarlo). Construido por normalize_match_odds.py
    a partir del JSON crudo en Match.odds_data (ver
    APIFootball.parse_fixture_odds).

    Corners guarda UNA linea compartida por ambos books (`corners_line`,
    sin prefijo) en vez de una escalera completa -- de-vigar dos books solo
    tiene sentido en la MISMA linea, asi que una linea compartida es un
    invariante que vale la pena codificar en el schema (sdd/value-bets-
    corners-shots, design D1). odds_data crudo se conserva, asi que
    normalize_match_odds --force puede re-derivar cualquier cosa despues.

    Separado de MatchOdds (fuente: Football-Data.co.uk CSVs) en vez de
    reusar sus columnas: mezclar dos fuentes en la misma fila conflaria
    snapshots de cuotas tomados en momentos distintos con semantica
    "pre-match" ambigua (ver decision en
    architecture/roadmap-api-football-endpoints, mismo criterio que separo
    MatchInjury de Injury). Util sobre todo para partidos SCHEDULED que
    Football-Data.co.uk todavia no cubre (las CSVs se publican con
    retraso), y como cross-check independiente para FINISHED.
    """
    match = models.OneToOneField(
        Match,
        on_delete=models.CASCADE,
        related_name='odds_apifootball'
    )
    fetched_at = models.DateTimeField(
        help_text="Timestamp del campo 'update' reportado por API-Football para este snapshot de cuotas"
    )

    b365_home = models.FloatField(null=True, blank=True, help_text='Bet365 Home Win odds')
    b365_draw = models.FloatField(null=True, blank=True)
    b365_away = models.FloatField(null=True, blank=True)
    b365_over25 = models.FloatField(null=True, blank=True, help_text='Bet365 Over 2.5 odds')
    b365_under25 = models.FloatField(null=True, blank=True)

    pinnacle_home = models.FloatField(null=True, blank=True, help_text='Pinnacle Home Win odds')
    pinnacle_draw = models.FloatField(null=True, blank=True)
    pinnacle_away = models.FloatField(null=True, blank=True)
    pinnacle_over25 = models.FloatField(null=True, blank=True, help_text='Pinnacle Over 2.5 odds')
    pinnacle_under25 = models.FloatField(null=True, blank=True)

    corners_line = models.FloatField(
        null=True, blank=True,
        help_text='Shared corners line (9.5, 10.5, ...) both books priced -- see APIFootball.parse_fixture_odds',
    )
    b365_corners_over = models.FloatField(null=True, blank=True, help_text='Bet365 Over corners_line odds')
    b365_corners_under = models.FloatField(null=True, blank=True, help_text='Bet365 Under corners_line odds')
    pinnacle_corners_over = models.FloatField(null=True, blank=True, help_text='Pinnacle Over corners_line odds')
    pinnacle_corners_under = models.FloatField(null=True, blank=True, help_text='Pinnacle Under corners_line odds')

    class Meta:
        db_table = 'match_odds_apifootball'
        verbose_name = 'Match Odds (API-Football)'
        verbose_name_plural = 'Match Odds (API-Football)'

    def __str__(self):
        return f"API-Football Odds: {self.match}"

    @property
    def fair_probs_1x2(self):
        """
        De-vigged 1X2 fair probabilities.

        Preference order: Pinnacle, then Bet365 (no closing-line/avg
        variants here, unlike MatchOdds — this source only tracks one
        pre-match snapshot per bookmaker).

        Returns:
            dict {'home': float, 'draw': float, 'away': float}, or None if no odds.
        """
        from predictions.ml.odds_utils import devig_proportional

        candidates = [
            (self.pinnacle_home, self.pinnacle_draw, self.pinnacle_away),
            (self.b365_home, self.b365_draw, self.b365_away),
        ]
        for h, d, a in candidates:
            if h and d and a:
                probs = devig_proportional([h, d, a])
                return {'home': probs[0], 'draw': probs[1], 'away': probs[2]}
        return None

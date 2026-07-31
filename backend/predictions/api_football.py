"""
API-Football.com Wrapper
Documentación: https://www.api-football.com/documentation-v3

Endpoints principales:
- /fixtures - Información de partidos
- /fixtures/headtohead - Historial COMPLETO de enfrentamientos directos
  entre dos equipos (todas las competiciones/temporadas que la API tenga
  registradas). get_head_to_head/parse_head_to_head se sincronizan via la
  accion `headtohead` de sync_apifootball.py, que escribe el modelo
  `HeadToHead` -- unica fuente de este modelo desde que se elimino el
  comando local `calculate_head_to_head.py` (calculaba esto mismo desde
  `Match` ya importados, pero dependia de tener años de historial ya
  sincronizados localmente).
- /fixtures/statistics - Estadísticas del partido (incluye xG)
- /fixtures/events - Eventos del partido (goles, tarjetas, cambios, VAR)
- /fixtures/lineups - Alineaciones (sin stats de rendimiento por jugador)
- /fixtures/players - Stats de rendimiento por jugador y partido (shots,
  passes, tackles, duels, rating). Ver parse_fixture_players() y
  normalize_match_players.py.
- /players - Plantilla + stats de temporada por liga
- /leagues - Cobertura de datos por liga/temporada
- /injuries - Lesiones y suspensiones. get_injuries/get_team_injuries
  (liga+temporada / equipo completo) sin comando que los use todavia.
  get_fixture_injuries (fixture-scoped) SI se usa: se sincroniza en
  `detail` junto con events/lineups/players y se normaliza a MatchInjury
  via normalize_match_injuries.py.
- /odds - Cuotas pre-partido (fixture-scoped). get_fixture_odds se
  sincroniza via la accion `odds` de sync_apifootball.py, guardado crudo
  en Match.odds_data (sin normalizar todavia, ver docstring del metodo).
  /odds/live (cuotas en vivo) NO esta implementado -- requeriria polling
  continuo durante el partido, infraestructura que este proyecto no tiene.
- /standings - Clasificación oficial
- /teams/statistics - Estadísticas acumuladas de un equipo por liga/temporada
- /coachs - Cuerpo técnico de un equipo (por team, no por liga/temporada).
  get_coach_by_team/parse_coach_entry se sincronizan via la acción `coachs`
  de sync_apifootball.py, guardado en el modelo Coach con
  `tenure_start_date` (inicio del tramo activo en `career`) como el dato
  concreto que habilita una futura feature de "new manager bounce".
- /players/topscorers, /players/topassists, /players/topyellowcards,
  /players/topredcards - Rankings top-20 por liga/temporada (mismo shape
  que /players, sin paginar). Ver get_top_players() y run_topstats en
  sync_apifootball.py.
- /teams - Usado SOLO para leer el objeto `venue` anidado (estadio home de
  un equipo: address/city/capacity/surface/image). get_team_venue se
  sincroniza via la accion `venue` de sync_apifootball.py, guardado en los
  campos `venue_*` de Team. /venues (id/name/city/country) no acepta un
  parametro `team`, por eso no se usa ese endpoint para esto.
"""

import requests
import time
import os
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()


class DailyQuotaExhausted(Exception):
    """Raised when the API-Football daily request quota is exhausted (at or
    below RateBudget's safety margin). Callers (e.g. sync_apifootball) should
    catch this to checkpoint and stop cleanly, resuming the next day."""
    pass


class RateBudget:
    """Tracks API-Football rate-limit budget from response headers.

    Ultra tier defaults: 900 requests/minute, 75,000 requests/day. Counters
    start at the configured limits and are updated from the
    `x-ratelimit-requests-remaining` (daily) and `x-ratelimit-remaining`
    (per-minute) response headers after each request (design ADR-3a).
    """

    def __init__(self, minute_limit=900, daily_limit=75000, safety_margin=50):
        self.minute_limit = minute_limit
        self.daily_limit = daily_limit
        self.safety_margin = safety_margin
        self.minute_remaining = minute_limit
        self.daily_remaining = daily_limit

    def update_from_headers(self, headers):
        """Update remaining-budget counters from an API-Football response's
        headers. Missing/unparseable headers leave the current counters
        unchanged."""
        daily = headers.get('x-ratelimit-requests-remaining')
        if daily is not None:
            try:
                self.daily_remaining = int(daily)
            except (TypeError, ValueError):
                pass

        minute = headers.get('x-ratelimit-remaining')
        if minute is not None:
            try:
                self.minute_remaining = int(minute)
            except (TypeError, ValueError):
                pass

    def check_daily_quota(self):
        """Raise DailyQuotaExhausted if daily_remaining has dropped to/below
        the safety margin. Call before issuing a request so the caller never
        spends budget it doesn't have."""
        if self.daily_remaining is not None and self.daily_remaining <= self.safety_margin:
            raise DailyQuotaExhausted(
                f"Daily quota exhausted: {self.daily_remaining} requests "
                f"remaining (safety margin {self.safety_margin})"
            )


class APIFootball:
    def __init__(self, api_key=None, rate_limit=900):
        """
        Args:
            api_key: API key de API-Football (si None, se obtiene de .env)
            rate_limit: Requests por minuto (900 para tier Ultra; usado como
                piso de espera fija en _wait_if_needed, el ritmo real lo
                gobiernan los headers vía self.budget)
        """
        self.api_key = api_key or os.getenv('API_KEY_FOOTBALL')
        if not self.api_key:
            raise ValueError("API_KEY_FOOTBALL no encontrada en .env")

        self.base_url = "https://v3.football.api-sports.io"
        self.headers = {
            'x-rapidapi-key': self.api_key,
            'x-rapidapi-host': 'v3.football.api-sports.io'
        }

        self.rate_limit = rate_limit  # Requests por minuto
        self.last_request_time = 0
        self.requests_made_today = 0
        self.requests_remaining = None
        self.budget = RateBudget()

        # Mapeo de competiciones
        self.LEAGUE_MAP = {
            'PL': 39,      # Premier League
            'PD': 140,     # La Liga
            'BL1': 78,     # Bundesliga
            'SA': 135,     # Serie A
            'FL1': 61,     # Ligue 1
            'CL': 2,       # Champions League
            'EL': 3,       # Europa League
            'ECL': 848,    # Europa Conference League
            'MLS': 253,    # MLS
            'DNK': 119,    # Superliga (Denmark)
            'NOR': 103,    # Eliteserien (Norway)
            'SCO': 179,    # Premiership (Scotland)
            'HNL': 210,    # HNL (Croatia)
            'NED': 88,     # Eredivisie (Netherlands)
            'POR': 94,     # Primeira Liga (Portugal)
            'BEL': 144,    # Jupiler Pro League (Belgium)
            'TUR': 203,    # Süper Lig (Turkey)
        }

    def _wait_if_needed(self):
        """Rate limiting"""
        current_time = time.time()
        time_since_last = current_time - self.last_request_time

        # Esperar al menos 60/rate_limit segundos entre requests
        min_interval = 60.0 / self.rate_limit

        if time_since_last < min_interval:
            wait_time = min_interval - time_since_last
            time.sleep(wait_time)

        self.last_request_time = time.time()

    def _make_request(self, endpoint, params=None):
        """Hacer request a la API con rate limiting"""
        self.budget.check_daily_quota()
        self._wait_if_needed()

        url = f"{self.base_url}/{endpoint}"

        try:
            response = requests.get(url, headers=self.headers, params=params, timeout=30)

            # Actualizar información de rate limiting
            self.requests_remaining = response.headers.get('x-ratelimit-requests-remaining')
            self.budget.update_from_headers(response.headers)

            if response.status_code == 200:
                data = response.json()
                return data

            elif response.status_code == 429:
                raise Exception("Rate limit exceeded. Espera antes de hacer más requests.")

            else:
                raise Exception(f"Error {response.status_code}: {response.text}")

        except requests.exceptions.RequestException as e:
            raise Exception(f"Request failed: {e}")

    # ============================================================================
    # FIXTURES - Partidos
    # ============================================================================

    def get_fixture(self, fixture_id):
        """
        Obtener información de un partido específico

        Args:
            fixture_id: ID del partido en API-Football

        Returns:
            dict con información del partido
        """
        params = {'id': fixture_id}
        response = self._make_request('fixtures', params)

        if response.get('results', 0) > 0:
            return response['response'][0]
        return None

    def get_fixtures_by_league_season(self, league_code, season):
        """
        Obtener todos los partidos de una liga en una temporada

        Args:
            league_code: 'PL', 'PD', 'BL1', 'SA', 'FL1', 'CL'
            season: Año (2024, 2023, etc.)

        Returns:
            Lista de partidos
        """
        if league_code not in self.LEAGUE_MAP:
            raise ValueError(f"Liga {league_code} no soportada")

        league_id = self.LEAGUE_MAP[league_code]
        params = {
            'league': league_id,
            'season': season
        }

        response = self._make_request('fixtures', params)

        if response.get('results', 0) > 0:
            return response['response']
        return []

    def get_fixtures_by_date(self, date, league_code=None):
        """
        Obtener partidos de una fecha específica

        Args:
            date: Fecha en formato 'YYYY-MM-DD' o datetime
            league_code: Opcional, filtrar por liga

        Returns:
            Lista de partidos
        """
        if isinstance(date, datetime):
            date = date.strftime('%Y-%m-%d')

        params = {'date': date}

        if league_code:
            if league_code not in self.LEAGUE_MAP:
                raise ValueError(f"Liga {league_code} no soportada")
            params['league'] = self.LEAGUE_MAP[league_code]

        response = self._make_request('fixtures', params)

        if response.get('results', 0) > 0:
            return response['response']
        return []

    def get_league_coverage(self, league_id, season):
        """
        Verificar si una liga/temporada tiene cobertura de estadísticas de
        partidos (fixtures.statistics_fixtures) antes de gastar budget en
        pedir /fixtures/statistics para toda la temporada (design ADR-3b).

        Args:
            league_id: ID de liga en API-Football (ver self.LEAGUE_MAP)
            season: Año (2024, 2023, etc.)

        Returns:
            bool: True si la temporada tiene statistics_fixtures=True.
                  False si no hay cobertura, la temporada no aparece en la
                  respuesta, o la liga no tiene datos.
        """
        params = {'id': league_id}
        response = self._make_request('leagues', params)

        league_data = response.get('response') or []
        if not league_data:
            return False

        seasons = league_data[0].get('seasons', [])
        for season_entry in seasons:
            if season_entry.get('year') == season:
                coverage = season_entry.get('coverage', {}) or {}
                fixtures_coverage = coverage.get('fixtures', {}) or {}
                return bool(fixtures_coverage.get('statistics_fixtures', False))

        return False

    def get_league_info(self, league_id):
        """
        Metadata completa de una liga desde /leagues?id=X: nombre, tipo
        (League/Cup), logo y pais (nombre/codigo/bandera). Companion de
        get_league_coverage (mismo endpoint, otro subconjunto de la respuesta) --
        NO reemplaza get_league_coverage, ese sigue haciendo su propio request
        por season.

        Args:
            league_id: ID de liga en API-Football (ver self.LEAGUE_MAP)

        Returns:
            dict con 'name', 'type', 'logo', 'country_name', 'country_code',
            'country_flag' (todos pueden ser None si la API no los trae), o
            None si la liga no existe / la respuesta viene vacia.
        """
        params = {'id': league_id}
        response = self._make_request('leagues', params)

        league_data = response.get('response') or []
        if not league_data:
            return None

        entry = league_data[0]
        league = entry.get('league') or {}
        country = entry.get('country') or {}

        return {
            'name': league.get('name'),
            'type': league.get('type'),
            'logo': league.get('logo'),
            'country_name': country.get('name'),
            'country_code': country.get('code'),
            'country_flag': country.get('flag'),
        }

    # ============================================================================
    # HEAD TO HEAD - Historial de enfrentamientos directos
    # ============================================================================

    # Subconjunto de FIXTURE_STATUS_MAP (sync_apifootball.py) que mapea a
    # 'FINISHED' -- duplicado aca (no importado desde el management command
    # para no crear una dependencia command -> api_football -> command)
    # porque parse_head_to_head necesita descartar fixtures SCHEDULED/
    # POSTPONED/etc antes de sumarlos a los totales.
    _H2H_FINISHED_CODES = {'FT', 'AET', 'PEN', 'AWD', 'WO'}

    def get_head_to_head(self, team1_id, team2_id):
        """
        Historial COMPLETO de enfrentamientos directos entre dos equipos,
        directo desde API-Football (`/fixtures/headtohead`) -- a diferencia
        del ya eliminado `calculate_head_to_head.py` (calculaba esto
        localmente recorriendo `Match` rows ya importados), este endpoint
        no depende de que la DB tenga años de historial importado para un
        par de equipos: la API devuelve el historial oficial completo
        (todas las competiciones/temporadas que tenga registradas), aunque
        este proyecto solo haya importado un puñado de temporadas recientes.

        No se pasa `league`/`season` como filtro -- justamente se quiere el
        historial completo, no acotado a lo que localmente se sincronizo.

        Args:
            team1_id: api_id (API-Football) del primer equipo
            team2_id: api_id (API-Football) del segundo equipo

        Returns:
            list de fixtures (mismo shape que /fixtures: fixture/league/
            teams/goals/score), orden mas reciente primero segun la API.
            Lista vacia si nunca se enfrentaron / la API no devuelve datos.
        """
        params = {'h2h': f'{team1_id}-{team2_id}'}
        response = self._make_request('fixtures/headtohead', params)

        if response.get('results', 0) > 0:
            return response['response']
        return []

    @staticmethod
    def parse_head_to_head(fixtures, team1_api_id, team2_api_id, recent_limit=10):
        """
        Agrega la respuesta cruda de `get_head_to_head` en los mismos
        totales que el ya eliminado `calculate_head_to_head.py` calculaba
        localmente desde `Match` (total_matches/team1_wins/team2_wins/
        draws/team1_goals/team2_goals/recent_matches), pero sumando sobre
        TODO el historial que la API conoce, no solo los partidos ya
        importados en esta DB.

        Solo cuentan los fixtures FINISHED (`fixture.status.short` en
        `_H2H_FINISHED_CODES`) -- un SCHEDULED/POSTPONED entre los dos
        equipos (si la API lo incluyera) no debe sumar a wins/draws/goals.

        `team1_api_id` fija que lado de cada resultado es "team1" en el
        output, sin importar quien jugo de local en cada partido puntual.
        El caller (`run_headtohead`) es responsable de pasar los ids en el
        mismo orden que despues usa para el `team1`/`team2` del modelo
        `HeadToHead` (team1 = Team.pk menor), asi los campos calzan
        directo sin necesidad de swap.

        Args:
            fixtures: lista cruda devuelta por get_head_to_head
            team1_api_id: api_id que se considera "team1" en el resultado
            team2_api_id: api_id que se considera "team2" en el resultado
            recent_limit: cuantos partidos recientes incluir en
                recent_matches (default 10, igual que el ya eliminado
                calculate_head_to_head.py)

        Returns:
            dict con total_matches, team1_wins, team2_wins, draws,
            team1_goals, team2_goals, recent_matches (lista de hasta
            recent_limit dicts: date/team1_venue/team1_score/team2_score/
            result/league_name/league_api_id/season -- liga/temporada del
            propio partido, NO necesariamente la que disparo el sync).
        """
        total_matches = 0
        team1_wins = 0
        team2_wins = 0
        draws = 0
        team1_goals = 0
        team2_goals = 0
        recent_matches = []

        for entry in fixtures or []:
            fixture = entry.get('fixture') or {}
            status_short = (fixture.get('status') or {}).get('short')
            if status_short not in APIFootball._H2H_FINISHED_CODES:
                continue

            teams = entry.get('teams') or {}
            goals = entry.get('goals') or {}
            league = entry.get('league') or {}

            home_id = (teams.get('home') or {}).get('id')

            if home_id == team1_api_id:
                t1_score = goals.get('home') or 0
                t2_score = goals.get('away') or 0
                t1_venue = 'H'
            elif home_id == team2_api_id:
                t1_score = goals.get('away') or 0
                t2_score = goals.get('home') or 0
                t1_venue = 'A'
            else:
                # Ninguno de los dos ids coincide con el home_id esperado --
                # respuesta inconsistente para este par, se descarta el
                # partido en vez de arriesgar un conteo incorrecto.
                continue

            total_matches += 1
            team1_goals += t1_score
            team2_goals += t2_score

            if t1_score > t2_score:
                team1_wins += 1
                result = 'W1'
            elif t1_score < t2_score:
                team2_wins += 1
                result = 'W2'
            else:
                draws += 1
                result = 'D'

            if len(recent_matches) < recent_limit:
                recent_matches.append({
                    'date': fixture.get('date'),
                    'team1_venue': t1_venue,
                    'team1_score': t1_score,
                    'team2_score': t2_score,
                    'result': result,
                    'league_name': league.get('name'),
                    'league_api_id': league.get('id'),
                    'season': league.get('season'),
                })

        return {
            'total_matches': total_matches,
            'team1_wins': team1_wins,
            'team2_wins': team2_wins,
            'draws': draws,
            'team1_goals': team1_goals,
            'team2_goals': team2_goals,
            'recent_matches': recent_matches,
        }

    # ============================================================================
    # STATISTICS - Estadísticas (incluye xG)
    # ============================================================================

    def get_fixture_statistics(self, fixture_id):
        """
        Obtener estadísticas de un partido (incluye xG)

        Args:
            fixture_id: ID del partido

        Returns:
            dict con estadísticas de ambos equipos
        """
        params = {'fixture': fixture_id}
        response = self._make_request('fixtures/statistics', params)

        if response.get('results', 0) > 0:
            return response['response']
        return None

    def extract_xg_from_statistics(self, statistics):
        """
        Extraer datos xG de las estadísticas

        Args:
            statistics: Respuesta de get_fixture_statistics()

        Returns:
            dict: {'home_xg': float, 'away_xg': float}
        """
        xg_data = {'home_xg': None, 'away_xg': None}

        if not statistics or len(statistics) < 2:
            return xg_data

        # statistics es una lista con 2 elementos: [home_team_stats, away_team_stats]
        for team_stats in statistics:
            stats_list = team_stats.get('statistics', [])
            team_name = team_stats.get('team', {}).get('name')

            # Buscar "expected_goals" en las estadísticas
            for stat in stats_list:
                if stat.get('type') == 'expected_goals':
                    xg_value = stat.get('value')

                    # Convertir a float (puede venir como string "2.3")
                    if xg_value is not None:
                        try:
                            xg_value = float(xg_value)
                        except (ValueError, TypeError):
                            xg_value = None

                    # Determinar si es home o away
                    # El primer elemento es home, el segundo es away
                    if statistics.index(team_stats) == 0:
                        xg_data['home_xg'] = xg_value
                    else:
                        xg_data['away_xg'] = xg_value

        return xg_data

    def map_statistics_to_match_fields(self, statistics):
        """
        Mapear la respuesta de get_fixture_statistics() a los nombres de
        campo del modelo Match. Portado desde
        futbol_predictions/api_football_client.py:193-269 (design ADR-3c).

        Diferencias respecto al mapper legado (ADR-3c, drift confirmado
        contra el modelo Match actual):
        - Se descartan saves_*/passes_* (no existen columnas destino).
        - Se conserva shots/corners/cards/fouls/offsides/possession.
        - xG queda a cargo de extract_xg_from_statistics (no se duplica aquí).
        - Un stat ausente o con value=None se mapea a None (no a 0), para
          distinguir "sin dato" de "cero" en las features de ML.

        Args:
            statistics: respuesta de get_fixture_statistics() -- lista de 2
                dicts: [home_team_stats, away_team_stats].

        Returns:
            dict con los campos de Match, o None si `statistics` es
            None/vacío/incompleto (menos de 2 equipos).
        """
        if not statistics or len(statistics) < 2:
            return None

        home_stats = statistics[0].get('statistics', []) or []
        away_stats = statistics[1].get('statistics', []) or []

        def get_stat_value(team_stats, stat_type):
            """Extraer el valor de una estadística por su `type`.
            None si el stat no está presente o su value es None."""
            for stat in team_stats:
                if stat.get('type') == stat_type:
                    value = stat.get('value')
                    if value is None:
                        return None
                    if isinstance(value, str) and '%' in value:
                        try:
                            return int(value.replace('%', ''))
                        except ValueError:
                            return None
                    return value
            return None

        return {
            # Tiros
            'shots_home': get_stat_value(home_stats, 'Total Shots'),
            'shots_away': get_stat_value(away_stats, 'Total Shots'),
            'shots_on_target_home': get_stat_value(home_stats, 'Shots on Goal'),
            'shots_on_target_away': get_stat_value(away_stats, 'Shots on Goal'),
            'shots_off_target_home': get_stat_value(home_stats, 'Shots off Goal'),
            'shots_off_target_away': get_stat_value(away_stats, 'Shots off Goal'),
            'shots_blocked_home': get_stat_value(home_stats, 'Blocked Shots'),
            'shots_blocked_away': get_stat_value(away_stats, 'Blocked Shots'),

            # Corners
            'corners_home': get_stat_value(home_stats, 'Corner Kicks'),
            'corners_away': get_stat_value(away_stats, 'Corner Kicks'),

            # Tarjetas
            'yellow_cards_home': get_stat_value(home_stats, 'Yellow Cards'),
            'yellow_cards_away': get_stat_value(away_stats, 'Yellow Cards'),
            'red_cards_home': get_stat_value(home_stats, 'Red Cards'),
            'red_cards_away': get_stat_value(away_stats, 'Red Cards'),

            # Faltas y fueras de juego
            'fouls_home': get_stat_value(home_stats, 'Fouls'),
            'fouls_away': get_stat_value(away_stats, 'Fouls'),
            'offsides_home': get_stat_value(home_stats, 'Offsides'),
            'offsides_away': get_stat_value(away_stats, 'Offsides'),

            # Posesión
            'possession_home': get_stat_value(home_stats, 'Ball Possession'),
            'possession_away': get_stat_value(away_stats, 'Ball Possession'),
        }

    # ============================================================================
    # EVENTS - Eventos del partido (goles, tarjetas, sustituciones)
    # ============================================================================

    def get_fixture_events(self, fixture_id):
        """
        Obtener eventos de un partido (goles, tarjetas, sustituciones)

        Args:
            fixture_id: ID del partido

        Returns:
            list de eventos del partido, o None si no hay resultados
        """
        params = {'fixture': fixture_id}
        response = self._make_request('fixtures/events', params)

        if response.get('results', 0) > 0:
            return response['response']
        return None

    # Mapeo (type, detail) -> MatchIncident.incident_type, verificado contra
    # 10.173 partidos reales (todos los distintos (type, detail) que
    # aparecen en Match.events_data fueron enumerados antes de escribir esta
    # tabla, no se adivinaron). 'Second Yellow'/'yellowRedCard' nunca
    # aparece en los datos de API-Football -- un jugador con doble amarilla
    # simplemente genera dos eventos 'Card'/'Yellow Card' (la roja, si la
    # hay, llega como un 'Card'/'Red Card' separado); yellowRedCard queda
    # sin usar para esta fuente, no es un bug de este parser.
    EVENT_TYPE_MAP = {
        ('goal', 'normal goal'): 'goal',
        ('goal', 'penalty'): 'penalty',
        ('goal', 'own goal'): 'ownGoal',
        ('goal', 'missed penalty'): 'missedPenalty',
        ('card', 'yellow card'): 'yellowCard',
        ('card', 'red card'): 'redCard',
    }

    @staticmethod
    def parse_events(events_data):
        """
        Normaliza la lista cruda de /fixtures/events (tal como se guarda en
        Match.events_data) a dicts listos para construir MatchIncident,
        preservando el orden cronológico original.

        Convención verificada con datos reales (no asumida de la
        documentación): en un evento de sustitución ('subst'), `player` es
        el jugador que SALE y `assist` es el que ENTRA. En un 'Own Goal',
        `team` es el equipo BENEFICIADO por el gol (no el equipo del
        jugador que lo convirtió en contra) -- confirmado cruzando un gol en
        contra real contra el lineup del anotador.

        Los eventos 'Var' (revisiones: "Goal confirmed", "Card upgrade",
        etc.) se mapean todos a 'var' con el detail original preservado en
        `raw_detail` -- API-Football no expone ahí una taxonomía más fina
        que valga la pena modelar como incidentes propios.

        Returns:
            list[dict] con keys: incident_type, time, time_added,
            team_api_id, player_api_id, player_name, assist_api_id,
            assist_name, raw_detail, comments, is_scoring_goal (True si
            suma al marcador: excluye 'Missed Penalty')
        """
        rows = []
        for event in events_data or []:
            raw_type = (event.get('type') or '').strip().lower()
            raw_detail_original = event.get('detail')
            raw_detail = (raw_detail_original or '').strip().lower()

            if raw_type == 'var':
                incident_type = 'var'
            elif raw_type == 'subst':
                incident_type = 'substitution'
            else:
                incident_type = APIFootball.EVENT_TYPE_MAP.get((raw_type, raw_detail))
                if incident_type is None:
                    # Tipo/detail no reconocido: no lo forzamos a una
                    # categoría incorrecta, se descarta.
                    continue

            time_info = event.get('time') or {}
            team_info = event.get('team') or {}
            player_info = event.get('player') or {}
            assist_info = event.get('assist') or {}

            rows.append({
                'incident_type': incident_type,
                'time': time_info.get('elapsed'),
                'time_added': time_info.get('extra'),
                'team_api_id': team_info.get('id'),
                'player_api_id': player_info.get('id'),
                'player_name': player_info.get('name'),
                'assist_api_id': assist_info.get('id'),
                'assist_name': assist_info.get('name'),
                'raw_detail': raw_detail_original,
                'comments': event.get('comments'),
                'is_scoring_goal': raw_type == 'goal' and raw_detail != 'missed penalty',
            })
        return rows

    # ============================================================================
    # LINEUPS - Alineaciones
    # ============================================================================

    def get_fixture_lineups(self, fixture_id):
        """
        Obtener alineaciones de un partido

        Args:
            fixture_id: ID del partido

        Returns:
            dict con alineaciones de ambos equipos
        """
        params = {'fixture': fixture_id}
        response = self._make_request('fixtures/lineups', params)

        if response.get('results', 0) > 0:
            return response['response']
        return None

    @staticmethod
    def parse_lineups(lineups_data):
        """
        Normaliza Match.lineups_data (dos entradas, una por equipo) a una
        lista plana de dicts, uno por jugador (titulares + suplentes).

        Esto SOLO da identidad/rol (quien arranco, quien quedo en el banco,
        dorsal, posicion de linea G/D/M/F) -- /fixtures/lineups no trae
        estadisticas de rendimiento (pases, duelos, toques). Eso viene de
        /fixtures/players (ver get_fixture_players/parse_fixture_players y
        normalize_match_players.py).

        Returns:
            list[dict] con keys: team_api_id, player_api_id, player_name,
            shirt_number, position, started (bool)
        """
        rows = []
        for team_lineup in lineups_data or []:
            team_api_id = (team_lineup.get('team') or {}).get('id')

            for entry in team_lineup.get('startXI') or []:
                player = entry.get('player') or {}
                rows.append({
                    'team_api_id': team_api_id,
                    'player_api_id': player.get('id'),
                    'player_name': player.get('name'),
                    'shirt_number': player.get('number'),
                    'position': player.get('pos'),
                    'started': True,
                })

            for entry in team_lineup.get('substitutes') or []:
                player = entry.get('player') or {}
                rows.append({
                    'team_api_id': team_api_id,
                    'player_api_id': player.get('id'),
                    'player_name': player.get('name'),
                    'shirt_number': player.get('number'),
                    'position': player.get('pos'),
                    'started': False,
                })
        return rows

    # ============================================================================
    # FIXTURES/PLAYERS - Rendimiento de jugador por partido
    # ============================================================================

    def get_fixture_players(self, fixture_id):
        """
        Obtener estadísticas de rendimiento por jugador de un partido
        (`/fixtures/players`): shots, passes, tackles, duels, dribbles,
        fouls, cards, rating, minutos. Complementa a /fixtures/lineups (que
        solo da identidad/rol) -- este es el endpoint que cierra el gap
        documentado en parse_lineups/normalize_match_lineups.py.

        Args:
            fixture_id: ID del partido

        Returns:
            dict con estadísticas de ambos equipos, o None si no hay datos
        """
        params = {'fixture': fixture_id}
        response = self._make_request('fixtures/players', params)

        if response.get('results', 0) > 0:
            return response['response']
        return None

    @staticmethod
    def parse_fixture_players(players_data):
        """
        Normaliza Match.players_data (dos entradas, una por equipo) a una
        lista plana de dicts, uno por jugador, con las estadísticas de
        rendimiento que /fixtures/players reporta.

        Campos de MatchPlayerStats que este endpoint NO cubre (verificado
        contra la respuesta real de la API, no solo la doc) -- quedan en su
        default (0/sin tocar), no hay dato equivalente:
        - shots_off_target, shots_blocked, big_chances_missed: la API solo
          da shots.total/shots.on, sin ese desglose.
        - passes_completed: la API solo da passes.total (volumen) y
          accuracy (%), no un conteo de pases completados (mismo gap ya
          documentado en PlayerStats.passes_completed).
        - accurate_crosses/total_crosses, big_chances_created: sin dato.
        - tackles_won, clearances: sin dato (solo tackles.total/blocks/
          interceptions).
        - aerials_won/aerials_lost, touches, dispossessed: sin dato (duels
          no distingue aéreo vs terrestre; no hay conteo de toques).
        - saves_inside_box, punches, runs_out, successful_runs_out,
          high_claims: sin dato de portero más allá de goals.saves.
        - Estadísticas de penalti (penalty.scored/missed/saved/won): el
          modelo MatchPlayerStats no tiene campos de penalti por partido;
          no se mapean (requeriría migración, fuera de alcance acá).

        goals/assists/yellow_card/red_card NO se mapean desde acá a
        propósito -- ya se backfillean desde MatchIncident (fuente más
        confiable, ver normalize_match_lineups.py); mezclar dos fuentes
        para el mismo campo genera drift en vez de resolverlo.

        Returns:
            list[dict] con keys: team_api_id, player_api_id, rating,
            minutes_played, shots, shots_on_target, passes_attempted,
            key_passes, tackles, interceptions, blocked_shots, duels_won,
            duels_lost, dribbles_successful, dribbles_attempted,
            was_fouled, fouls_committed, offsides, saves
        """
        def _to_float(value):
            try:
                return float(value)
            except (TypeError, ValueError):
                return None

        rows = []
        for team_block in players_data or []:
            team_api_id = (team_block.get('team') or {}).get('id')

            for entry in team_block.get('players') or []:
                player = entry.get('player') or {}
                stats_list = entry.get('statistics') or []
                if not stats_list:
                    continue
                stats = stats_list[0] or {}

                games = stats.get('games') or {}
                shots = stats.get('shots') or {}
                goals = stats.get('goals') or {}
                passes = stats.get('passes') or {}
                tackles = stats.get('tackles') or {}
                duels = stats.get('duels') or {}
                dribbles = stats.get('dribbles') or {}
                fouls = stats.get('fouls') or {}

                duels_total = duels.get('total')
                duels_won = duels.get('won')
                duels_lost = (
                    duels_total - duels_won
                    if duels_total is not None and duels_won is not None
                    else None
                )

                rows.append({
                    'team_api_id': team_api_id,
                    'player_api_id': player.get('id'),
                    'rating': _to_float(games.get('rating')),
                    'minutes_played': games.get('minutes') or 0,
                    'shots': shots.get('total') or 0,
                    'shots_on_target': shots.get('on') or 0,
                    'passes_attempted': passes.get('total') or 0,
                    'key_passes': passes.get('key') or 0,
                    'tackles': tackles.get('total') or 0,
                    'interceptions': tackles.get('interceptions') or 0,
                    'blocked_shots': tackles.get('blocks') or 0,
                    'duels_won': duels_won or 0,
                    'duels_lost': duels_lost or 0,
                    'dribbles_successful': dribbles.get('success') or 0,
                    'dribbles_attempted': dribbles.get('attempts') or 0,
                    'was_fouled': fouls.get('drawn') or 0,
                    'fouls_committed': fouls.get('committed') or 0,
                    'offsides': stats.get('offsides') or 0,
                    'saves': goals.get('saves'),
                })
        return rows

    # ============================================================================
    # FIXTURES/INJURIES - Ausencias por partido (fixture-scoped)
    # ============================================================================

    def get_fixture_injuries(self, fixture_id):
        """
        Obtener jugadores ausentes por lesion/suspension para UN partido
        puntual (`/injuries?fixture=`). Distinto de get_injuries/
        get_team_injuries (listado por liga+temporada o por equipo
        completo): este metodo es fixture-scoped, mismo patron que
        get_fixture_statistics/get_fixture_events/get_fixture_lineups/
        get_fixture_players -- pensado para llamarse una vez por partido
        dentro de la accion `detail` de sync_apifootball.

        A diferencia de esos otros endpoints, la respuesta de /injuries NO
        viene agrupada en dos bloques home/away -- es una lista plana de
        entradas, cada una con su propio bloque `player`/`team` (ver
        parse_injuries).

        Args:
            fixture_id: ID del partido

        Returns:
            list de entradas crudas (una por jugador ausente), o None si
            no hay resultados
        """
        params = {'fixture': fixture_id}
        response = self._make_request('injuries', params)

        if response.get('results', 0) > 0:
            return response['response']
        return None

    @staticmethod
    def parse_injuries(injuries_data):
        """
        Normaliza Match.injuries_data (lista cruda de /fixtures/injuries) a
        una lista plana de dicts, uno por jugador ausente.

        El campo `player.type` que reporta la API es 'Missing Fixture' o
        'Questionable' -- NO es un estado de ciclo de vida como los de
        Injury (injured/doubtful/recovering/fit), por eso se preserva tal
        cual en `injury_type` en vez de mapearse a esos choices (ver
        docstring de MatchInjury).

        Returns:
            list[dict] con keys: player_api_id, player_name, team_api_id,
            injury_type, reason (puede ser None)
        """
        rows = []
        for entry in injuries_data or []:
            player = entry.get('player') or {}
            team = entry.get('team') or {}

            rows.append({
                'player_api_id': player.get('id'),
                'player_name': player.get('name'),
                'team_api_id': team.get('id'),
                'injury_type': player.get('type'),
                'reason': player.get('reason'),
            })
        return rows

    # ============================================================================
    # FIXTURES/ODDS - Cuotas pre-partido (fixture-scoped)
    # ============================================================================

    def get_fixture_odds(self, fixture_id):
        """
        Obtener cuotas pre-partido para UN partido puntual (`/odds?fixture=`),
        mismo patron fixture-scoped que get_fixture_statistics/get_fixture_events/
        get_fixture_lineups/get_fixture_players/get_fixture_injuries -- pensado
        para llamarse una vez por partido dentro de una accion de
        sync_apifootball.

        La respuesta trae, por bookmaker, una lista de mercados (`bets`) con
        sus valores (`values`) -- NO hay un set fijo de bookmakers ni de
        mercados por fixture (varia segun cobertura real de la API para ese
        partido). No se intenta mapear acá a bookmakers/mercados especificos
        (ej. Bet365/Pinnacle, Match Winner/Over Under) porque esos nombres no
        pudieron verificarse contra la documentacion oficial (bloqueada para
        fetch automatico) -- se persiste crudo en Match.odds_data y la
        normalizacion a columnas especificas queda para un comando separado,
        una vez que se pueda inspeccionar la forma real de la respuesta con
        una cuenta activa.

        Nota: /odds solo cubre cuotas PRE-partido. Cuotas en vivo
        (`/odds/live`) son un endpoint distinto, con semantica de polling
        continuo durante el partido -- fuera de alcance de este metodo.

        Args:
            fixture_id: ID del partido

        Returns:
            list de entradas crudas (una por fixture, normalmente una sola
            con `bookmakers` anidado), o None si no hay resultados
        """
        params = {'fixture': fixture_id}
        response = self._make_request('odds', params)

        if response.get('results', 0) > 0:
            return response['response']
        return None

    # Mapeo bookmaker.name -> prefijo de campo, mismos dos bookmakers y
    # mismo naming (b365_/pinnacle_) que ya usa MatchOdds para Football-
    # Data.co.uk (asi odds_utils no necesita adaptarse
    # para consumir esta fuente). Verificado contra una respuesta real de
    # /odds (fixture 1591936, 13 bookmakers) antes de escribir esta tabla,
    # no asumido de la documentacion -- ver
    # architecture/roadmap-api-football-endpoints.
    ODDS_BOOKMAKER_PREFIX_MAP = {
        'Bet365': 'b365',
        'Pinnacle': 'pinnacle',
    }
    ODDS_MARKET_1X2 = 'Match Winner'
    ODDS_MARKET_OU25 = 'Goals Over/Under'
    ODDS_MARKET_CORNERS = 'Corners Over Under'
    # Model lines that corners fair-probability lookups key off (design D3/
    # D5) -- used here only to rank candidate shared lines by distance, NOT
    # to enforce the 1.0 bound (that lives in value_bets._market_corners).
    ODDS_CORNERS_MODEL_LINES = (9.5, 10.5)

    @staticmethod
    def parse_fixture_odds(odds_data):
        """
        Normaliza Match.odds_data (respuesta cruda de /odds) a un dict
        plano con las cuotas 1X2, Over/Under 2.5 y Corners Over/Under de
        Bet365 y Pinnacle.

        Estructura real verificada (fixture 1591936, no asumida de la
        doc -- ver docstring de ODDS_BOOKMAKER_PREFIX_MAP): odds_data es
        una lista con UNA entrada `{fixture, update, bookmakers: [...]}`.
        Cada bookmaker es `{id, name, bets: [...]}`; cada bet es
        `{id, name, values: [{value, odd}]}` con `odd` como STRING (hay
        que castear). El bet 'Goals Over/Under' trae TODAS las lineas
        juntas en la misma lista de values (ej. 'Over 1.5', 'Over 2.5',
        'Over 3.5', ...) -- hay que filtrar por el string de la linea
        exacta que interesa, no asumir una entrada por linea. 'Corners
        Over Under' tiene la misma forma pero, a diferencia de goals, la
        linea NO es una constante del modelo -- hay que elegir UNA linea
        compartida por ambos books (ver mas abajo).

        Corners: a diferencia de 1X2/O-U2.5, un book solo no alcanza --
        de-vigar dos books en lineas distintas no tiene sentido (design
        D1/D2). Se arma una "escalera" por book (`{linea: (over, under)}`,
        solo lineas con AMBOS lados presentes), se descartan lineas
        enteras (design D3 -- 'Over 10' es push market, no comparable a
        P(C>9.5) del modelo), y de la INTERSECCION de lineas completas de
        ambos books se elige la mas cercana a una linea del modelo (9.5 o
        10.5), empatando hacia la linea mas baja -- lo que en la practica
        prioriza una linea exacta del modelo si esta presente. El bound de
        distancia 1.0 NO se aplica aca (queda crudo para inspeccion); lo
        aplica el resolver (value_bets._market_corners, design D5).

        Bookmaker/mercado no encontrados para este fixture quedan en None
        (cobertura de /odds varia por partido) -- no bloquea el resto de
        los campos.

        Args:
            odds_data: el valor de Match.odds_data (puede ser None/vacio)

        Returns:
            dict con keys fetched_at (string ISO del campo 'update', o
            None), b365_home/draw/away, b365_over25/under25,
            pinnacle_home/draw/away, pinnacle_over25/under25,
            corners_line, b365_corners_over/under,
            pinnacle_corners_over/under -- o None si odds_data no trae
            ningun bookmaker.
        """
        if not odds_data:
            return None

        entry = odds_data[0] if isinstance(odds_data, list) else odds_data
        bookmakers = entry.get('bookmakers') or []
        if not bookmakers:
            return None

        def _to_float(value):
            try:
                return float(value)
            except (TypeError, ValueError):
                return None

        result = {
            'fetched_at': entry.get('update'),
            'b365_home': None, 'b365_draw': None, 'b365_away': None,
            'b365_over25': None, 'b365_under25': None,
            'pinnacle_home': None, 'pinnacle_draw': None, 'pinnacle_away': None,
            'pinnacle_over25': None, 'pinnacle_under25': None,
            'corners_line': None,
            'b365_corners_over': None, 'b365_corners_under': None,
            'pinnacle_corners_over': None, 'pinnacle_corners_under': None,
        }

        # Per-book corners ladder: {prefix: {line: {'over': odd, 'under': odd}}}
        corners_ladder = {}

        for bookmaker in bookmakers:
            prefix = APIFootball.ODDS_BOOKMAKER_PREFIX_MAP.get(bookmaker.get('name'))
            if prefix is None:
                continue

            for bet in bookmaker.get('bets') or []:
                bet_name = bet.get('name')
                values = bet.get('values') or []

                if bet_name == APIFootball.ODDS_MARKET_1X2:
                    for v in values:
                        side = (v.get('value') or '').strip().lower()
                        odd = _to_float(v.get('odd'))
                        if side == 'home':
                            result[f'{prefix}_home'] = odd
                        elif side == 'draw':
                            result[f'{prefix}_draw'] = odd
                        elif side == 'away':
                            result[f'{prefix}_away'] = odd

                elif bet_name == APIFootball.ODDS_MARKET_OU25:
                    for v in values:
                        label = (v.get('value') or '').strip().lower()
                        odd = _to_float(v.get('odd'))
                        if label == 'over 2.5':
                            result[f'{prefix}_over25'] = odd
                        elif label == 'under 2.5':
                            result[f'{prefix}_under25'] = odd

                elif bet_name == APIFootball.ODDS_MARKET_CORNERS:
                    for v in values:
                        parts = (v.get('value') or '').strip().split()
                        if len(parts) != 2:
                            continue
                        side, line_str = parts[0].lower(), parts[1]
                        if side not in ('over', 'under'):
                            continue
                        line = _to_float(line_str)
                        if line is None or line % 1 != 0.5:
                            continue  # D3: whole-number lines are a push market, excluded
                        odd = _to_float(v.get('odd'))
                        corners_ladder.setdefault(prefix, {}).setdefault(line, {})[side] = odd

        b365_full_lines = {
            line: (sides['over'], sides['under'])
            for line, sides in corners_ladder.get('b365', {}).items()
            if 'over' in sides and 'under' in sides
        }
        pinnacle_full_lines = {
            line: (sides['over'], sides['under'])
            for line, sides in corners_ladder.get('pinnacle', {}).items()
            if 'over' in sides and 'under' in sides
        }
        shared_lines = set(b365_full_lines) & set(pinnacle_full_lines)
        if shared_lines:
            def _distance_to_model_line(line):
                return min(abs(line - model) for model in APIFootball.ODDS_CORNERS_MODEL_LINES)

            chosen_line = min(shared_lines, key=lambda line: (_distance_to_model_line(line), line))
            result['corners_line'] = chosen_line
            result['b365_corners_over'], result['b365_corners_under'] = b365_full_lines[chosen_line]
            result['pinnacle_corners_over'], result['pinnacle_corners_under'] = pinnacle_full_lines[chosen_line]

        return result

    # ============================================================================
    # PLAYERS - Jugadores y estadisticas de temporada
    # ============================================================================

    def get_players(self, league_code, season, page=1):
        """
        Obtener una pagina de jugadores (con estadisticas de temporada) de
        una liga. El endpoint /players esta paginado (20 jugadores por
        pagina, verificado con la API real); iterar hasta
        response['paging']['total'] es responsabilidad del caller
        (sync_apifootball.run_players).

        Args:
            league_code: 'PL', 'PD', etc.
            season: Año
            page: Numero de pagina (1-indexed, como lo espera la API)

        Returns:
            El response completo de la API (dict con 'response', 'paging'),
            no solo la lista, porque el caller necesita 'paging' para saber
            cuando parar.
        """
        if league_code not in self.LEAGUE_MAP:
            raise ValueError(f"Liga {league_code} no soportada")

        league_id = self.LEAGUE_MAP[league_code]
        params = {
            'league': league_id,
            'season': season,
            'page': page,
        }
        return self._make_request('players', params)

    # Endpoints de rankings top-20 de jugadores por liga/temporada. Mismo
    # shape de entry que /players (uno por jugador, con 'player'/
    # 'statistics'), reutilizable con parse_player_entry() -- la unica
    # diferencia real es que estos NO estan paginados (un solo response,
    # sin 'paging').
    TOP_PLAYERS_ENDPOINTS = {
        'topscorers': 'players/topscorers',
        'topassists': 'players/topassists',
        'topyellowcards': 'players/topyellowcards',
        'topredcards': 'players/topredcards',
    }

    def get_top_players(self, kind, league_code, season):
        """
        Obtener el ranking top-20 (sin paginar) de un stat de jugadores para
        una liga/temporada.

        Args:
            kind: una de las keys de TOP_PLAYERS_ENDPOINTS ('topscorers',
                'topassists', 'topyellowcards', 'topredcards')
            league_code: 'PL', 'PD', etc.
            season: Año

        Returns:
            El response completo de la API (dict con 'response'), sin
            'paging' -- a diferencia de get_players(), este endpoint
            devuelve el top-20 completo en una sola llamada.
        """
        if kind not in self.TOP_PLAYERS_ENDPOINTS:
            raise ValueError(f"Kind {kind} no soportado")

        if league_code not in self.LEAGUE_MAP:
            raise ValueError(f"Liga {league_code} no soportada")

        league_id = self.LEAGUE_MAP[league_code]
        params = {
            'league': league_id,
            'season': season,
        }
        return self._make_request(self.TOP_PLAYERS_ENDPOINTS[kind], params)

    # Categorias de posicion devueltas por games.position -> abreviatura
    # usada por Player.position en este proyecto (GK/DF/MF/FW), verificado
    # contra una respuesta real de /players (ver PR de normalizacion).
    POSITION_MAP = {
        'goalkeeper': 'GK',
        'defender': 'DF',
        'midfielder': 'MF',
        'attacker': 'FW',
    }

    @staticmethod
    def _parse_measurement_cm_kg(value):
        """'188 cm' -> 188, '83 kg' -> 83. None/valor no numerico -> None."""
        if not value:
            return None
        digits = ''.join(ch for ch in value if ch.isdigit())
        return int(digits) if digits else None

    @staticmethod
    def parse_player_entry(entry, league_id=None):
        """
        Parsea un item de /players (uno por jugador) a (player_fields,
        stints) donde `stints` es la lista de temporadas/equipos con stats
        (un jugador puede tener mas de un stint en la misma consulta si
        `statistics` trae mas de una liga -- ej. domestic cup ademas de la
        liga; se filtra a `league_id` si se pasa, para quedarse solo con el
        stint de la competicion que se esta sincronizando).

        Returns:
            (player_fields: dict, stints: list[dict])
        """
        p = entry.get('player') or {}
        birth = p.get('birth') or {}

        player_fields = {
            'api_id': p.get('id'),
            'name': p.get('name'),
            'nationality': p.get('nationality'),
            'date_of_birth': birth.get('date') or None,
            'photo': p.get('photo'),
            'height_cm': APIFootball._parse_measurement_cm_kg(p.get('height')),
            'weight_kg': APIFootball._parse_measurement_cm_kg(p.get('weight')),
        }

        stints = []
        for stat in entry.get('statistics') or []:
            stat_league_id = (stat.get('league') or {}).get('id')
            if league_id is not None and stat_league_id != league_id:
                continue

            games = stat.get('games') or {}
            goals = stat.get('goals') or {}
            shots = stat.get('shots') or {}
            passes = stat.get('passes') or {}
            tackles = stat.get('tackles') or {}
            dribbles = stat.get('dribbles') or {}
            fouls = stat.get('fouls') or {}
            cards = stat.get('cards') or {}
            penalty = stat.get('penalty') or {}

            position_raw = (games.get('position') or '').strip().lower()

            stints.append({
                'team_api_id': (stat.get('team') or {}).get('id'),
                'season': (stat.get('league') or {}).get('season'),
                'position': APIFootball.POSITION_MAP.get(position_raw),
                'shirt_number': games.get('number'),
                'matches_played': games.get('appearences') or 0,
                'starts': games.get('lineups') or 0,
                'minutes_played': games.get('minutes') or 0,
                'goals': goals.get('total') or 0,
                'assists': goals.get('assists') or 0,
                'goals_conceded': goals.get('conceded'),
                'saves': goals.get('saves'),
                'shots_total': shots.get('total') or 0,
                'shots_on_target': shots.get('on') or 0,
                'passes_attempted': passes.get('total') or 0,
                'key_passes': passes.get('key') or 0,
                'pass_completion_pct': passes.get('accuracy') or 0,
                'tackles': tackles.get('total') or 0,
                'interceptions': tackles.get('interceptions') or 0,
                'blocks': tackles.get('blocks') or 0,
                'dribbles_attempted': dribbles.get('attempts') or 0,
                'dribbles_completed': dribbles.get('success') or 0,
                'fouls_committed': fouls.get('committed') or 0,
                'fouls_drawn': fouls.get('drawn') or 0,
                'yellow_cards': cards.get('yellow') or 0,
                'red_cards': cards.get('red') or 0,
                'penalties_scored': penalty.get('scored') or 0,
                'penalties_attempted': (penalty.get('scored') or 0) + (penalty.get('missed') or 0),
                'pens_saved': penalty.get('saved'),
            })
        return player_fields, stints

    # ============================================================================
    # INJURIES - Lesiones
    # ============================================================================

    def get_injuries(self, league_code, season):
        """
        Obtener lesiones de una liga

        Args:
            league_code: 'PL', 'PD', etc.
            season: Año

        Returns:
            Lista de lesiones
        """
        if league_code not in self.LEAGUE_MAP:
            raise ValueError(f"Liga {league_code} no soportada")

        league_id = self.LEAGUE_MAP[league_code]
        params = {
            'league': league_id,
            'season': season
        }

        response = self._make_request('injuries', params)

        if response.get('results', 0) > 0:
            return response['response']
        return []

    def get_team_injuries(self, team_id):
        """
        Obtener lesiones de un equipo específico

        Args:
            team_id: ID del equipo en API-Football

        Returns:
            Lista de lesiones del equipo
        """
        params = {'team': team_id}
        response = self._make_request('injuries', params)

        if response.get('results', 0) > 0:
            return response['response']
        return []

    # ============================================================================
    # STANDINGS - Clasificación
    # ============================================================================

    def get_standings(self, league_code, season):
        """
        Obtener clasificación de una liga

        Args:
            league_code: 'PL', 'PD', etc.
            season: Año

        Returns:
            Clasificación
        """
        if league_code not in self.LEAGUE_MAP:
            raise ValueError(f"Liga {league_code} no soportada")

        league_id = self.LEAGUE_MAP[league_code]
        params = {
            'league': league_id,
            'season': season
        }

        response = self._make_request('standings', params)

        if response.get('results', 0) > 0:
            return response['response']
        return []

    def parse_standings(self, standings_response):
        """
        Aplana la respuesta de get_standings() a filas listas para upsert.

        La API anida `league.standings` como lista de grupos (una sola lista
        para ligas regulares, varias para fases de grupos de copas como la
        Champions League); esto itera todos los grupos y devuelve una lista
        plana de dicts, uno por equipo, con el `group` de cada fila
        preservado como campo (no se pierde info al aplanar).

        Args:
            standings_response: el valor devuelto por get_standings()

        Returns:
            list[dict] con keys: team_api_id, team_name, rank, points,
            goals_diff, group, form, status, description, y los splits
            all/home/away (played/win/draw/lose/goals_for/goals_against)
        """
        rows = []
        for league_entry in standings_response or []:
            groups = (league_entry.get('league') or {}).get('standings') or []
            for group in groups:
                for row in group:
                    all_stats = row.get('all') or {}
                    home_stats = row.get('home') or {}
                    away_stats = row.get('away') or {}
                    rows.append({
                        'team_api_id': (row.get('team') or {}).get('id'),
                        'team_name': (row.get('team') or {}).get('name'),
                        'rank': row.get('rank'),
                        'points': row.get('points'),
                        'goals_diff': row.get('goalsDiff'),
                        'group': row.get('group'),
                        'form': row.get('form'),
                        'status': row.get('status'),
                        'description': row.get('description'),
                        'played': all_stats.get('played', 0),
                        'win': all_stats.get('win', 0),
                        'draw': all_stats.get('draw', 0),
                        'lose': all_stats.get('lose', 0),
                        'goals_for': (all_stats.get('goals') or {}).get('for', 0),
                        'goals_against': (all_stats.get('goals') or {}).get('against', 0),
                        'home_played': home_stats.get('played', 0),
                        'home_win': home_stats.get('win', 0),
                        'home_draw': home_stats.get('draw', 0),
                        'home_lose': home_stats.get('lose', 0),
                        'home_goals_for': (home_stats.get('goals') or {}).get('for', 0),
                        'home_goals_against': (home_stats.get('goals') or {}).get('against', 0),
                        'away_played': away_stats.get('played', 0),
                        'away_win': away_stats.get('win', 0),
                        'away_draw': away_stats.get('draw', 0),
                        'away_lose': away_stats.get('lose', 0),
                        'away_goals_for': (away_stats.get('goals') or {}).get('for', 0),
                        'away_goals_against': (away_stats.get('goals') or {}).get('against', 0),
                    })
        return rows

    def get_coach_by_team(self, team_id):
        """
        Obtener el/los cuerpo(s) técnico(s) actuales de un equipo (/coachs?team=).

        A diferencia de /standings (por liga+temporada), este endpoint es
        por equipo -- no requiere `LEAGUE_MAP`, solo el `api_id` del Team.

        Args:
            team_id: api_id de Team (API-Football team id)

        Returns:
            Lista de entradas crudas de coach (normalmente 0 o 1, puede haber
            más de una si hubo cambio de DT reciente y la API todavía lista
            ambos)
        """
        params = {'team': team_id}
        response = self._make_request('coachs', params)

        if response.get('results', 0) > 0:
            return response['response']
        return []

    @staticmethod
    def parse_coach_entry(entry):
        """
        Normaliza una entrada cruda de /coachs a un dict listo para upsert.

        `tenure_start_date` se deriva del entry de `career` con `end=None`
        (tramo activo = equipo actual). Si por dato inconsistente de la API
        hay más de uno con `end=None`, se toma el primero encontrado -- no se
        valida más allá de eso, la API es la fuente de verdad.

        Args:
            entry: un elemento de la lista devuelta por get_coach_by_team()

        Returns:
            dict con keys: api_id, name, nationality, birth_date, photo,
            team_api_id, tenure_start_date, career_data (la lista `career`
            cruda, sin modificar)
        """
        birth = entry.get('birth') or {}
        team = entry.get('team') or {}
        career = entry.get('career') or []
        current_stint = next((c for c in career if c.get('end') is None), None)

        return {
            'api_id': entry.get('id'),
            'name': entry.get('name'),
            'nationality': entry.get('nationality'),
            'birth_date': birth.get('date') or None,
            'photo': entry.get('photo'),
            'team_api_id': team.get('id'),
            'tenure_start_date': (current_stint or {}).get('start'),
            'career_data': career,
        }

    # ============================================================================
    # TEAM STATISTICS - Estadísticas acumuladas de un equipo en una temporada
    # ============================================================================

    def get_team_statistics(self, team_id, league_code, season):
        """
        Obtener estadísticas acumuladas de un equipo en una liga/temporada
        (`/teams/statistics`).

        A diferencia de get_fixture_statistics (un partido puntual), este
        endpoint devuelve agregados ya calculados por la API: W/D/L, goles
        a favor/en contra (total y splits local/visitante), clean sheets,
        failed to score, forma reciente como string W/D/L, rachas, etc. No
        incluye xG (eso solo está en /fixtures/statistics, por partido).

        Args:
            team_id: id de equipo de API-Football (Team.api_id)
            league_code: 'PL', 'PD', etc. (clave de LEAGUE_MAP)
            season: Año

        Returns:
            dict con la respuesta cruda de la API, o None si no hay datos
        """
        if league_code not in self.LEAGUE_MAP:
            raise ValueError(f"Liga {league_code} no soportada")

        league_id = self.LEAGUE_MAP[league_code]
        params = {
            'team': team_id,
            'league': league_id,
            'season': season,
        }

        response = self._make_request('teams/statistics', params)

        if response.get('results', 0) > 0:
            return response['response']
        return None

    def parse_team_statistics(self, statistics):
        """
        Mapear la respuesta de get_team_statistics() a los nombres de campo
        del modelo TeamStats.

        Solo cubre los campos que este endpoint realmente reporta. Quedan
        fuera de este mapper (siguen a cargo de calculate_team_stats, que
        los deriva localmente desde los Match almacenados):
        - xG (avg_xg_for/against, xg_overperformance, total_xg_*): no existe
          en /teams/statistics, solo en /fixtures/statistics por partido.
        - form_points/form_goals_for/form_goals_against: la API solo da un
          string de forma (ej. "WWDWL"), no puntos/goles promedio de los
          últimos partidos.
        - btts_count/over_25_count: el `under_over` de este endpoint cuenta
          partidos donde ESTE equipo superó una línea de goles propios, no
          si el marcador combinado del partido superó 2.5 o si ambos
          anotaron -- no es el mismo dato, así que no se mapea acá.

        Args:
            statistics: el dict devuelto por get_team_statistics() (o None)

        Returns:
            dict listo para pasar como parte de `defaults` en
            TeamStats.objects.update_or_create(), o {} si statistics es None
        """
        if not statistics:
            return {}

        fixtures = statistics.get('fixtures') or {}
        played = fixtures.get('played') or {}
        wins = fixtures.get('wins') or {}
        draws = fixtures.get('draws') or {}
        loses = fixtures.get('loses') or {}

        goals = statistics.get('goals') or {}
        goals_for_total = (goals.get('for') or {}).get('total') or {}
        goals_against_total = (goals.get('against') or {}).get('total') or {}
        goals_for_avg = (goals.get('for') or {}).get('average') or {}
        goals_against_avg = (goals.get('against') or {}).get('average') or {}

        clean_sheet = statistics.get('clean_sheet') or {}
        failed_to_score = statistics.get('failed_to_score') or {}

        def _to_float(value):
            try:
                return float(value)
            except (TypeError, ValueError):
                return 0.0

        return {
            'matches_played': played.get('total') or 0,
            'wins': wins.get('total') or 0,
            'draws': draws.get('total') or 0,
            'losses': loses.get('total') or 0,
            'goals_for': goals_for_total.get('total') or 0,
            'goals_against': goals_against_total.get('total') or 0,

            'home_matches': played.get('home') or 0,
            'home_wins': wins.get('home') or 0,
            'home_draws': draws.get('home') or 0,
            'home_losses': loses.get('home') or 0,
            'home_goals_for': goals_for_total.get('home') or 0,
            'home_goals_against': goals_against_total.get('home') or 0,

            'away_matches': played.get('away') or 0,
            'away_wins': wins.get('away') or 0,
            'away_draws': draws.get('away') or 0,
            'away_losses': loses.get('away') or 0,
            'away_goals_for': goals_for_total.get('away') or 0,
            'away_goals_against': goals_against_total.get('away') or 0,

            'avg_goals_for': _to_float(goals_for_avg.get('total')),
            'avg_goals_against': _to_float(goals_against_avg.get('total')),
            'clean_sheets': clean_sheet.get('total') or 0,
            'failed_to_score': failed_to_score.get('total') or 0,
        }

    # ============================================================================
    # VENUES - Estadio local de un equipo (roadmap gap #6)
    # ============================================================================

    def get_team_venue(self, team_id):
        """
        Obtener el estadio local de un equipo (`/teams?id=`).

        /venues (id/name/city/country) NO acepta un parametro `team` -- el
        unico lugar donde API-Football expone el estadio HOME de un equipo
        puntual es anidado en la respuesta de /teams (confirmado por busqueda
        externa antes de escribir esto, la doc oficial esta bloqueada para
        fetch automatico igual que para /odds, ver ODDS_BOOKMAKER_PREFIX_MAP).
        Por eso este metodo pega a /teams (no a /venues) aunque solo nos
        interese el campo `venue` de la respuesta.

        Args:
            team_id: api_id de Team (API-Football team id)

        Returns:
            dict crudo del objeto `venue` (id, name, address, city, capacity,
            surface, image), o None si el equipo no tiene resultados
        """
        params = {'id': team_id}
        response = self._make_request('teams', params)

        if response.get('results', 0) > 0:
            return (response['response'][0] or {}).get('venue')
        return None

    @staticmethod
    def parse_venue_entry(venue):
        """
        Normaliza el objeto `venue` crudo de get_team_venue() a los nombres
        de campo `venue_*` del modelo Team.

        Args:
            venue: el dict devuelto por get_team_venue() (puede ser None)

        Returns:
            dict con keys venue_api_id, venue_name, venue_address,
            venue_city, venue_capacity, venue_surface, venue_image, o {} si
            venue es None (mismo patron que parse_team_statistics con
            statistics=None)
        """
        if not venue:
            return {}

        return {
            'venue_api_id': venue.get('id'),
            'venue_name': venue.get('name'),
            'venue_address': venue.get('address'),
            'venue_city': venue.get('city'),
            'venue_capacity': venue.get('capacity'),
            'venue_surface': venue.get('surface'),
            'venue_image': venue.get('image'),
        }

    # ============================================================================
    # UTILITIES
    # ============================================================================

    def get_remaining_requests(self):
        """Obtener número de requests restantes"""
        return self.requests_remaining

    def map_team_name(self, api_football_name):
        """
        Mapear nombre de equipo de API-Football a nuestro sistema

        Args:
            api_football_name: Nombre del equipo en API-Football

        Returns:
            Nombre normalizado
        """
        # Mapeo manual de nombres comunes
        NAME_MAP = {
            'Manchester United': 'Man United',
            'Manchester City': 'Man City',
            'Tottenham': 'Tottenham',
            'West Ham United': 'West Ham',
            'Wolverhampton Wanderers': 'Wolves',
            'Brighton & Hove Albion': 'Brighton',
            'Newcastle United': 'Newcastle',
            'Nottingham Forest': 'Nottingham Forest',
        }

        return NAME_MAP.get(api_football_name, api_football_name)


# ============================================================================
# FUNCIONES DE PRUEBA
# ============================================================================

if __name__ == "__main__":
    print("=" * 80)
    print("TEST DE API-FOOTBALL - OBTENCIÓN DE xG")
    print("=" * 80)

    api = APIFootball()

    # Probar obtener partidos recientes de Premier League
    print("\n[1] Obteniendo partidos recientes de Premier League 2024...")

    try:
        fixtures = api.get_fixtures_by_league_season('PL', 2024)
        print(f"Total partidos encontrados: {len(fixtures)}")

        if fixtures:
            # Tomar un partido finalizado
            finished_fixture = None
            for fixture in fixtures:
                if fixture['fixture']['status']['short'] == 'FT':
                    finished_fixture = fixture
                    break

            if finished_fixture:
                fixture_id = finished_fixture['fixture']['id']
                home = finished_fixture['teams']['home']['name']
                away = finished_fixture['teams']['away']['name']
                score_home = finished_fixture['goals']['home']
                score_away = finished_fixture['goals']['away']

                print(f"\nPartido seleccionado (ID: {fixture_id}):")
                print(f"  {home} {score_home} - {score_away} {away}")

                # Obtener estadísticas con xG
                print(f"\n[2] Obteniendo estadísticas y xG del partido...")
                stats = api.get_fixture_statistics(fixture_id)

                if stats:
                    xg = api.extract_xg_from_statistics(stats)
                    print(f"\n  xG Home: {xg['home_xg']}")
                    print(f"  xG Away: {xg['away_xg']}")

                    if xg['home_xg'] is not None:
                        print(f"\n  ✓ xG OBTENIDO EXITOSAMENTE!")
                    else:
                        print(f"\n  ⚠ xG no disponible para este partido")
                else:
                    print("  No se pudieron obtener estadísticas")

        print(f"\n[3] Requests restantes: {api.get_remaining_requests()}")

    except Exception as e:
        print(f"\nError: {e}")

    print("\n" + "=" * 80)

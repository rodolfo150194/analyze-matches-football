"""
API-Football.com Wrapper
Documentación: https://www.api-football.com/documentation-v3

Endpoints principales:
- /fixtures - Información de partidos
- /fixtures/statistics - Estadísticas del partido (incluye xG)
- /fixtures/lineups - Alineaciones
- /injuries - Lesiones y suspensiones
- /standings - Clasificación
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

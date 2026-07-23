"""
Comando Django para importar datos de ligas desde Football-Data.co.uk
Uso: python manage.py import_leagues --years 2015-2024
"""

from django.core.management.base import BaseCommand
from django.utils import timezone
from predictions.models import Competition, Team, Match, MatchOdds
import requests
import pandas as pd
from io import StringIO
from datetime import datetime


class Command(BaseCommand):
    help = 'Importa datos históricos desde Football-Data.co.uk CSVs'

    def add_arguments(self, parser):
        parser.add_argument(
            '--years',
            type=str,
            default='2015-2024',
            help='Rango de años (ej: 2015-2024)'
        )
        parser.add_argument(
            '--competitions',
            type=str,
            default='PL,PD,BL1,SA,FL1',
            help='Códigos de competiciones separados por coma'
        )

    def handle(self, *args, **options):
        # Parse años
        year_range = options['years'].split('-')
        start_year = int(year_range[0])
        end_year = int(year_range[1])
        seasons = list(range(start_year, end_year + 1))

        # Parse competiciones
        competitions = options['competitions'].split(',')

        self.stdout.write("="*70)
        self.stdout.write(self.style.SUCCESS('IMPORTACIÓN DESDE FOOTBALL-DATA.CO.UK'))
        self.stdout.write("="*70)
        self.stdout.write(f"Competiciones: {', '.join(competitions)}")
        self.stdout.write(f"Temporadas: {seasons[0]}-{seasons[-1]}")
        self.stdout.write(f"Total: {len(competitions)} x {len(seasons)} = {len(competitions)*len(seasons)} combinaciones")
        self.stdout.write("")

        total_imported = 0

        for comp_code in competitions:
            for season in seasons:
                imported = self.import_season(comp_code, season)
                total_imported += imported

        self.stdout.write("")
        self.stdout.write("="*70)
        self.stdout.write(self.style.SUCCESS(f'COMPLETADO: {total_imported} partidos importados'))
        self.stdout.write("="*70)

    def import_season(self, comp_code, season):
        """Importar una temporada específica"""

        # Mapeo de competiciones a códigos CSV
        COMPETITION_CSV_CODES = {
            'PL': {'csv': 'E0', 'name': 'Premier League', 'country': 'England'},
            'PD': {'csv': 'SP1', 'name': 'La Liga', 'country': 'Spain'},
            'BL1': {'csv': 'D1', 'name': 'Bundesliga', 'country': 'Germany'},
            'SA': {'csv': 'I1', 'name': 'Serie A', 'country': 'Italy'},
            'FL1': {'csv': 'F1', 'name': 'Ligue 1', 'country': 'France'},
        }

        if comp_code not in COMPETITION_CSV_CODES:
            self.stdout.write(self.style.ERROR(f'Competición {comp_code} no soportada'))
            return 0

        comp_info = COMPETITION_CSV_CODES[comp_code]
        csv_code = comp_info['csv']

        # Construir URL
        season_str = f"{str(season)[2:]}{str(season+1)[2:]}"
        url = f"https://www.football-data.co.uk/mmz4281/{season_str}/{csv_code}.csv"

        self.stdout.write(f"\n{comp_code} {season}/{season+1}:")
        self.stdout.write(f"  Descargando: {url}")

        try:
            # Descargar CSV
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            df = pd.read_csv(StringIO(response.text), encoding='utf-8')

            self.stdout.write(f"  Descargado: {len(df)} partidos")

            # Asegurar competición
            competition, created = Competition.objects.get_or_create(
                code=comp_code,
                defaults={
                    'name': comp_info['name'],
                    'country': comp_info['country']
                }
            )

            if created:
                self.stdout.write(f"  Competición creada: {comp_info['name']}")

            imported = 0
            updated = 0

            # Procesar cada partido
            for idx, row in df.iterrows():
                try:
                    # Parsear fecha
                    date_str = str(row.get('Date', ''))
                    if not date_str or date_str == 'nan':
                        continue

                    try:
                        if len(date_str.split('/')[-1]) == 2:
                            match_date = datetime.strptime(date_str, '%d/%m/%y')
                        else:
                            match_date = datetime.strptime(date_str, '%d/%m/%Y')
                    except:
                        continue

                    # Obtener equipos
                    home_team_name = str(row.get('HomeTeam', '')).strip()
                    away_team_name = str(row.get('AwayTeam', '')).strip()

                    if not home_team_name or not away_team_name:
                        continue

                    # Crear o obtener equipos
                    home_team, _ = Team.objects.get_or_create(
                        name=home_team_name,
                        defaults={
                            'short_name': home_team_name[:30],
                            'tla': home_team_name[:3].upper(),
                            'competition': competition
                        }
                    )

                    away_team, _ = Team.objects.get_or_create(
                        name=away_team_name,
                        defaults={
                            'short_name': away_team_name[:30],
                            'tla': away_team_name[:3].upper(),
                            'competition': competition
                        }
                    )

                    # Obtener resultados
                    fthg = row.get('FTHG')
                    ftag = row.get('FTAG')

                    # Verificar si ya existe (buscar por fecha, equipos y competición)
                    # IMPORTANTE: Buscar primero para evitar duplicados
                    existing_matches = Match.objects.filter(
                        competition=competition,
                        season=season,
                        home_team=home_team,
                        away_team=away_team,
                        utc_date__date=match_date.date()
                    )

                    if existing_matches.exists():
                        # Ya existe, actualizar el primero
                        match = existing_matches.first()
                        created = False
                    else:
                        # No existe, crear nuevo
                        match = Match.objects.create(
                            competition=competition,
                            season=season,
                            home_team=home_team,
                            away_team=away_team,
                            utc_date=match_date,
                            status='FINISHED' if pd.notna(fthg) else 'SCHEDULED',
                            home_score=int(fthg) if pd.notna(fthg) else None,
                            away_score=int(ftag) if pd.notna(ftag) else None,
                        )
                        created = True

                    # Actualizar campos básicos (para partidos existentes y nuevos)
                    match.status = 'FINISHED' if pd.notna(fthg) else 'SCHEDULED'
                    match.home_score = int(fthg) if pd.notna(fthg) else None
                    match.away_score = int(ftag) if pd.notna(ftag) else None

                    # Half-time scores
                    if 'HTHG' in row and pd.notna(row['HTHG']):
                        match.home_score_ht = int(row['HTHG'])
                    if 'HTAG' in row and pd.notna(row['HTAG']):
                        match.away_score_ht = int(row['HTAG'])

                    # Match information
                    if 'Attendance' in row and pd.notna(row['Attendance']):
                        try:
                            match.attendance = int(row['Attendance'])
                        except:
                            pass
                    if 'Referee' in row and pd.notna(row['Referee']):
                        match.referee = str(row['Referee'])

                    # Shots
                    if 'HS' in row and pd.notna(row['HS']):
                        match.shots_home = int(row['HS'])
                    if 'AS' in row and pd.notna(row['AS']):
                        match.shots_away = int(row['AS'])
                    if 'HST' in row and pd.notna(row['HST']):
                        match.shots_on_target_home = int(row['HST'])
                    if 'AST' in row and pd.notna(row['AST']):
                        match.shots_on_target_away = int(row['AST'])

                    # Corners
                    if 'HC' in row and pd.notna(row['HC']):
                        match.corners_home = int(row['HC'])
                    if 'AC' in row and pd.notna(row['AC']):
                        match.corners_away = int(row['AC'])

                    # Fouls and offsides
                    if 'HF' in row and pd.notna(row['HF']):
                        match.fouls_home = int(row['HF'])
                    if 'AF' in row and pd.notna(row['AF']):
                        match.fouls_away = int(row['AF'])
                    if 'HO' in row and pd.notna(row['HO']):
                        match.offsides_home = int(row['HO'])
                    if 'AO' in row and pd.notna(row['AO']):
                        match.offsides_away = int(row['AO'])

                    # Cards
                    if 'HY' in row and pd.notna(row['HY']):
                        match.yellow_cards_home = int(row['HY'])
                    if 'AY' in row and pd.notna(row['AY']):
                        match.yellow_cards_away = int(row['AY'])
                    if 'HR' in row and pd.notna(row['HR']):
                        match.red_cards_home = int(row['HR'])
                    if 'AR' in row and pd.notna(row['AR']):
                        match.red_cards_away = int(row['AR'])

                    # Additional statistics
                    if 'HHW' in row and pd.notna(row['HHW']):
                        match.hit_woodwork_home = int(row['HHW'])
                    if 'AHW' in row and pd.notna(row['AHW']):
                        match.hit_woodwork_away = int(row['AHW'])
                    if 'HFKC' in row and pd.notna(row['HFKC']):
                        match.free_kicks_conceded_home = int(row['HFKC'])
                    if 'AFKC' in row and pd.notna(row['AFKC']):
                        match.free_kicks_conceded_away = int(row['AFKC'])
                    if 'HBP' in row and pd.notna(row['HBP']):
                        match.booking_points_home = int(row['HBP'])
                    if 'ABP' in row and pd.notna(row['ABP']):
                        match.booking_points_away = int(row['ABP'])

                    # --- Betting Odds: save to MatchOdds (separate model) ---
                    # Helper: read float or None safely
                    def _f(col):
                        val = row.get(col)
                        try:
                            return float(val) if pd.notna(val) else None
                        except (TypeError, ValueError):
                            return None

                    odds_data = {}

                    # 1X2 pre-match — Pinnacle (column changed over seasons)
                    odds_data['pinnacle_home'] = _f('PSH') or _f('PH')
                    odds_data['pinnacle_draw'] = _f('PSD') or _f('PD')
                    odds_data['pinnacle_away'] = _f('PSA') or _f('PA')

                    # 1X2 pre-match — Bet365
                    odds_data['b365_home'] = _f('B365H')
                    odds_data['b365_draw'] = _f('B365D')
                    odds_data['b365_away'] = _f('B365A')

                    # 1X2 pre-match — market aggregates
                    odds_data['avg_home'] = _f('AvgH') or _f('BbAvH')
                    odds_data['avg_draw'] = _f('AvgD') or _f('BbAvD')
                    odds_data['avg_away'] = _f('AvgA') or _f('BbAvA')
                    odds_data['max_home'] = _f('MaxH') or _f('BbMxH')
                    odds_data['max_draw'] = _f('MaxD') or _f('BbMxD')
                    odds_data['max_away'] = _f('MaxA') or _f('BbMxA')

                    # 1X2 CLOSING (available in more recent seasons)
                    odds_data['pinnacle_c_home'] = _f('PSCH')
                    odds_data['pinnacle_c_draw'] = _f('PSCD')
                    odds_data['pinnacle_c_away'] = _f('PSCA')
                    odds_data['b365_c_home'] = _f('B365CH')
                    odds_data['b365_c_draw'] = _f('B365CD')
                    odds_data['b365_c_away'] = _f('B365CA')
                    odds_data['avg_c_home'] = _f('AvgCH')
                    odds_data['avg_c_draw'] = _f('AvgCD')
                    odds_data['avg_c_away'] = _f('AvgCA')
                    odds_data['max_c_home'] = _f('MaxCH')
                    odds_data['max_c_draw'] = _f('MaxCD')
                    odds_data['max_c_away'] = _f('MaxCA')

                    # O/U 2.5 pre-match
                    odds_data['b365_over25'] = _f('B365>2.5')
                    odds_data['b365_under25'] = _f('B365<2.5')
                    odds_data['pinnacle_over25'] = _f('P>2.5')
                    odds_data['pinnacle_under25'] = _f('P<2.5')
                    odds_data['avg_over25'] = _f('Avg>2.5') or _f('BbAv>2.5')
                    odds_data['avg_under25'] = _f('Avg<2.5') or _f('BbAv<2.5')
                    odds_data['max_over25'] = _f('Max>2.5') or _f('BbMx>2.5')
                    odds_data['max_under25'] = _f('Max<2.5') or _f('BbMx<2.5')

                    # O/U 2.5 CLOSING
                    odds_data['pinnacle_c_over25'] = _f('PC>2.5')
                    odds_data['pinnacle_c_under25'] = _f('PC<2.5')
                    odds_data['b365_c_over25'] = _f('B365C>2.5')
                    odds_data['b365_c_under25'] = _f('B365C<2.5')
                    odds_data['avg_c_over25'] = _f('AvgC>2.5')
                    odds_data['avg_c_under25'] = _f('AvgC<2.5')

                    # Asian Handicap
                    odds_data['ah_line'] = _f('AHh')
                    odds_data['ah_home'] = _f('MaxAHH')
                    odds_data['ah_away'] = _f('MaxAHA')
                    odds_data['avg_ah_home'] = _f('AvgAHH') or _f('BbAvAHH')
                    odds_data['avg_ah_away'] = _f('AvgAHA') or _f('BbAvAHA')
                    odds_data['b365_ah_line'] = _f('B365AH')
                    odds_data['b365_ah_home'] = _f('B365AHH')
                    odds_data['b365_ah_away'] = _f('B365AHA')

                    # Only save MatchOdds if we got at least one real value
                    if any(v is not None for v in odds_data.values()):
                        MatchOdds.objects.update_or_create(
                            match=match,
                            defaults={k: v for k, v in odds_data.items() if v is not None}
                        )

                    match.save()

                    if created:
                        imported += 1
                    else:
                        updated += 1

                except Exception as e:
                    self.stdout.write(self.style.WARNING(f"  Error fila {idx}: {e}"))
                    continue

            self.stdout.write(self.style.SUCCESS(f"  [OK] {imported} nuevos importados, {updated} actualizados"))
            return imported + updated

        except Exception as e:
            self.stdout.write(self.style.ERROR(f"  [ERROR] {e}"))
            return 0

"""
Generate Historical Predictions Command
Creates predictions for past matches using the trained model
This enables backtesting with real match data
"""
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone
from datetime import datetime, timedelta, time
from predictions.models import Match, Prediction, Competition
from predictions.ml.predictor import EnhancedPredictor
from predictions.ml.enhanced_features import EnhancedFeatureEngineer
import os
from decimal import Decimal


class Command(BaseCommand):
    help = 'Generate predictions for historical finished matches'

    def add_arguments(self, parser):
        # Date range
        parser.add_argument(
            '--start-date',
            type=str,
            help='Start date (YYYY-MM-DD). Default: 90 days ago'
        )
        parser.add_argument(
            '--end-date',
            type=str,
            help='End date (YYYY-MM-DD). Default: today'
        )

        # Filters
        parser.add_argument(
            '--competitions',
            type=str,
            help='Competition codes (comma-separated, e.g., PL,PD,BL1)'
        )

        # Options
        parser.add_argument(
            '--batch-size',
            type=int,
            default=100,
            help='Number of matches to process per batch (default: 100)'
        )
        parser.add_argument(
            '--overwrite',
            action='store_true',
            help='Overwrite existing predictions'
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Simulate without creating prediction records'
        )
        parser.add_argument(
            '--verbose',
            action='store_true',
            help='Show detailed error messages'
        )

    def handle(self, *args, **options):
        # Parse dates and convert to timezone-aware datetimes
        if options['end_date']:
            end_date_naive = datetime.strptime(options['end_date'], '%Y-%m-%d')
            end_date = timezone.make_aware(datetime.combine(end_date_naive.date(), time(hour=23, minute=59, second=59)))
        else:
            end_date = timezone.now()

        if options['start_date']:
            start_date_naive = datetime.strptime(options['start_date'], '%Y-%m-%d')
            start_date = timezone.make_aware(datetime.combine(start_date_naive.date(), time(hour=0, minute=0, second=0)))
        else:
            start_date = end_date - timedelta(days=90)

        self.stdout.write(self.style.SUCCESS(f"\n{'='*70}"))
        self.stdout.write(self.style.SUCCESS(f"GENERATE HISTORICAL PREDICTIONS"))
        self.stdout.write(self.style.SUCCESS(f"{'='*70}\n"))

        self.stdout.write(f"Date Range: {start_date} to {end_date}")

        # Load trained model
        self.stdout.write("\nLoading trained model...")
        predictor = EnhancedPredictor()

        model_path = 'predictions/ml/enhanced_models.pkl'
        if not os.path.exists(model_path):
            self.stdout.write(self.style.ERROR(f"\n[ERROR] Model file not found: {model_path}"))
            self.stdout.write(self.style.WARNING("\nYou need to train the model first:"))
            self.stdout.write("  python manage.py train_models --competitions PL,PD,BL1,SA,FL1 --seasons 2020,2021,2022,2023,2024")
            return

        try:
            predictor.load_models(model_path)
            self.stdout.write(self.style.SUCCESS("[OK] Model loaded successfully"))
        except Exception as e:
            self.stdout.write(self.style.ERROR(f"\n[ERROR] Error loading model: {str(e)}"))
            return

        # Build query filters
        filters = Q(status='FINISHED') & Q(utc_date__gte=start_date) & Q(utc_date__lte=end_date)

        if options['competitions']:
            comp_codes = [c.strip() for c in options['competitions'].split(',')]
            filters &= Q(competition__code__in=comp_codes)
            self.stdout.write(f"Competitions: {', '.join(comp_codes)}")

        # Get finished matches without predictions (or all if --overwrite)
        if options['overwrite']:
            matches = Match.objects.filter(filters)
            self.stdout.write(self.style.WARNING("Mode: Overwriting existing predictions"))
        else:
            # Only matches without predictions
            matches = Match.objects.filter(filters).exclude(
                id__in=Prediction.objects.filter(match__in=Match.objects.filter(filters)).values_list('match_id', flat=True)
            )
            self.stdout.write("Mode: Only creating new predictions (use --overwrite to replace existing)")

        matches = matches.select_related('home_team', 'away_team', 'competition').order_by('utc_date')

        total_matches = matches.count()
        self.stdout.write(f"Total Matches: {total_matches}")

        if total_matches == 0:
            self.stdout.write(self.style.WARNING("\nNo matches found to process"))
            return

        if options['dry_run']:
            self.stdout.write(self.style.WARNING("\n[DRY-RUN] Simulation mode - No predictions will be saved\n"))

        # Process matches in batches
        batch_size = options['batch_size']
        predictions_created = 0
        predictions_updated = 0
        predictions_failed = 0

        self.stdout.write(f"\nProcessing {total_matches} matches in batches of {batch_size}...\n")

        # Initialize feature engineer
        feature_engineer = EnhancedFeatureEngineer()

        for i in range(0, total_matches, batch_size):
            batch_matches = matches[i:i + batch_size]
            batch_num = (i // batch_size) + 1
            total_batches = (total_matches + batch_size - 1) // batch_size

            self.stdout.write(f"Batch {batch_num}/{total_batches} ({len(batch_matches)} matches)...")

            for match in batch_matches:
                try:
                    # Generate prediction for this match
                    prediction_data = self._generate_prediction(match, predictor, feature_engineer)

                    if prediction_data:
                        if not options['dry_run']:
                            # Create or update prediction
                            prediction, created = Prediction.objects.update_or_create(
                                match=match,
                                defaults=prediction_data
                            )

                            if created:
                                predictions_created += 1
                            else:
                                predictions_updated += 1
                        else:
                            predictions_created += 1  # Count as "would be created"

                    else:
                        predictions_failed += 1
                        if options['verbose']:
                            self.stdout.write(self.style.WARNING(f"  [FAILED] {match.home_team.short_name} vs {match.away_team.short_name} ({match.utc_date}) - No prediction data returned"))

                except Exception as e:
                    predictions_failed += 1
                    if options['verbose']:
                        import traceback
                        self.stdout.write(self.style.ERROR(f"  [ERROR] {match.home_team.short_name} vs {match.away_team.short_name}: {str(e)}"))
                        self.stdout.write(traceback.format_exc())

            # Progress update
            processed = min(i + batch_size, total_matches)
            progress = (processed / total_matches) * 100
            self.stdout.write(f"  Progress: {processed}/{total_matches} ({progress:.1f}%)")

        # Print summary
        self.stdout.write(self.style.SUCCESS(f"\n{'='*70}"))
        self.stdout.write(self.style.SUCCESS(f"GENERATION SUMMARY"))
        self.stdout.write(self.style.SUCCESS(f"{'='*70}\n"))

        if not options['dry_run']:
            self.stdout.write(self.style.SUCCESS(f"[+] Predictions Created: {predictions_created}"))
            if predictions_updated > 0:
                self.stdout.write(self.style.WARNING(f"[~] Predictions Updated: {predictions_updated}"))
        else:
            self.stdout.write(self.style.WARNING(f"[DRY-RUN] Would Create: {predictions_created} predictions"))

        if predictions_failed > 0:
            self.stdout.write(self.style.ERROR(f"[-] Failed: {predictions_failed}"))

        total_success = predictions_created + predictions_updated
        if total_matches > 0:
            success_rate = (total_success / total_matches) * 100
            self.stdout.write(f"\nSuccess Rate: {success_rate:.1f}%")

        self.stdout.write(self.style.SUCCESS(f"\n{'='*70}\n"))

        if not options['dry_run'] and total_success > 0:
            self.stdout.write(self.style.SUCCESS("[OK] Historical predictions generated successfully!"))
            self.stdout.write("\nNext step - Run backtest:")
            self.stdout.write("  python manage.py backtest --user yourusername --dry-run")

    def _generate_prediction(self, match, predictor, feature_engineer):
        """
        Generate prediction for a single match
        Returns dict with prediction data or None if failed
        """
        try:
            # Make prediction using the correct method signature
            predictions = predictor.predict_match(
                home_team_id=match.home_team.id,
                away_team_id=match.away_team.id,
                match_date=match.utc_date,
                competition_id=match.competition.id,
                season=match.season,
                use_ensemble=True
            )

            if not predictions or 'result' not in predictions:
                return None

            # Extract result probabilities
            result = predictions.get('result', {})
            if not result or 'home_win' not in result:
                return None

            # Build prediction data dict
            prediction_data = {
                'prob_home_win': Decimal(str(result.get('home_win', 0))),
                'prob_draw': Decimal(str(result.get('draw', 0))),
                'prob_away_win': Decimal(str(result.get('away_win', 0))),
                'confidence_score': Decimal(str(predictions.get('confidence', 0.5))),
            }

            # Add optional predictions if available
            # Over/Under 2.5
            if 'over_under' in predictions and predictions['over_under']:
                ou = predictions['over_under']
                if 'over_25' in ou:
                    prediction_data['prob_over_25'] = Decimal(str(ou['over_25']))

            # BTTS
            if 'btts' in predictions and predictions['btts']:
                btts = predictions['btts']
                if 'yes' in btts:
                    prediction_data['prob_btts'] = Decimal(str(btts['yes']))

            # Corners
            if 'corners' in predictions and predictions['corners']:
                corners = predictions['corners']
                if 'over_95' in corners:
                    prediction_data['prob_over_95_corners'] = Decimal(str(corners['over_95']))
                if 'over_105' in corners:
                    prediction_data['prob_over_105_corners'] = Decimal(str(corners['over_105']))

            # Expected Goals
            if 'xg' in predictions and predictions['xg']:
                xg = predictions['xg']
                if 'home' in xg:
                    prediction_data['expected_goals_home'] = Decimal(str(xg['home']))
                if 'away' in xg:
                    prediction_data['expected_goals_away'] = Decimal(str(xg['away']))

            # Predicted Score
            if 'predicted_score' in predictions and predictions['predicted_score']:
                score = predictions['predicted_score']
                if 'home' in score:
                    prediction_data['predicted_score_home'] = int(score['home'])
                if 'away' in score:
                    prediction_data['predicted_score_away'] = int(score['away'])

            # Asian Handicap probabilities
            if 'asian_handicap' in predictions:
                ah_probs = predictions['asian_handicap']
                for line, probs in ah_probs.items():
                    # Store as JSON or specific fields
                    # For now, we'll skip detailed AH storage
                    pass

            return prediction_data

        except Exception as e:
            # Log error but don't crash
            return None

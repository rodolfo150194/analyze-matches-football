"""
Backtesting Management Command
Simulates historical bets based on model predictions and calculates performance metrics
"""
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.db.models import Q, Sum, Count, Avg
from django.utils import timezone
from decimal import Decimal
from datetime import datetime, timedelta
from predictions.models import Match, Prediction, Bet, Bankroll, Competition, MatchOdds
from predictions.ml.odds_utils import devig_proportional, edge as calc_edge, best_odds as pick_best
import sys

User = get_user_model()


class Command(BaseCommand):
    help = 'Backtest betting strategy with historical predictions'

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
        parser.add_argument(
            '--markets',
            type=str,
            default='1X2,OVER_25,BTTS',
            help='Bet types to test (comma-separated). Default: 1X2,OVER_25,BTTS'
        )

        # Strategy parameters
        parser.add_argument(
            '--min-edge',
            type=float,
            default=0.03,
            help='Minimum edge threshold (default: 0.03 = 3%%)'
        )
        parser.add_argument(
            '--kelly-fraction',
            type=float,
            default=0.25,
            help='Kelly fraction for stake sizing (default: 0.25 = quarter Kelly)'
        )
        parser.add_argument(
            '--bankroll',
            type=float,
            default=1000.00,
            help='Initial bankroll (default: 1000.00)'
        )
        parser.add_argument(
            '--max-stake',
            type=float,
            default=50.00,
            help='Maximum stake per bet (default: 50.00)'
        )

        # User
        parser.add_argument(
            '--user',
            type=str,
            help='Username for backtest bets (required unless --dry-run)'
        )

        # Options
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Simulate without creating bet records'
        )
        parser.add_argument(
            '--clear-existing',
            action='store_true',
            help='Delete existing backtest bets for this user before running'
        )
        parser.add_argument(
            '--market-blend',
            type=float,
            default=0.0,
            help=(
                'Blend model probability with de-vigged market probability '
                'before comparing to edge threshold. '
                '0.0 = pure model (default), 0.3 = 70%% model + 30%% market. '
                'The closing line is the market\'s best estimate; blending '
                'reduces false positives from overfit model predictions.'
            )
        )

    def handle(self, *args, **options):
        # Parse dates
        end_date = datetime.strptime(options['end_date'], '%Y-%m-%d').date() if options['end_date'] else timezone.now().date()
        start_date = datetime.strptime(options['start_date'], '%Y-%m-%d').date() if options['start_date'] else (end_date - timedelta(days=90))

        self.stdout.write(self.style.SUCCESS(f"\n{'='*70}"))
        self.stdout.write(self.style.SUCCESS(f"BACKTESTING STRATEGY"))
        self.stdout.write(self.style.SUCCESS(f"{'='*70}\n"))

        self.stdout.write(f"Date Range: {start_date} to {end_date}")
        self.stdout.write(f"Min Edge: {options['min_edge']*100:.1f}%")
        self.stdout.write(f"Kelly Fraction: {options['kelly_fraction']}")
        self.stdout.write(f"Initial Bankroll: €{options['bankroll']:.2f}")
        self.stdout.write(f"Max Stake: €{options['max_stake']:.2f}\n")

        # Get user (if not dry-run)
        user = None
        bankroll_obj = None
        if not options['dry_run']:
            if not options['user']:
                self.stdout.write(self.style.ERROR("Error: --user is required unless using --dry-run"))
                return

            try:
                user = User.objects.get(username=options['user'])
                self.stdout.write(self.style.SUCCESS(f"User: {user.username}"))

                # Get or create bankroll
                bankroll_obj, created = Bankroll.objects.get_or_create(
                    user=user,
                    defaults={
                        'initial_balance': Decimal(str(options['bankroll'])),
                        'currency': 'EUR'
                    }
                )
                if created:
                    self.stdout.write(self.style.SUCCESS(f"Created bankroll for {user.username}"))
                else:
                    self.stdout.write(self.style.WARNING(f"Using existing bankroll: €{bankroll_obj.initial_balance}"))

                # Clear existing backtest bets if requested
                if options['clear_existing']:
                    deleted_count = Bet.objects.filter(user=user, source='BACKTEST').delete()[0]
                    self.stdout.write(self.style.WARNING(f"Deleted {deleted_count} existing backtest bets\n"))

            except User.DoesNotExist:
                self.stdout.write(self.style.ERROR(f"User '{options['user']}' not found"))
                return

        # Build query filters
        filters = Q(status='FINISHED') & Q(utc_date__gte=start_date) & Q(utc_date__lte=end_date)

        if options['competitions']:
            comp_codes = [c.strip() for c in options['competitions'].split(',')]
            filters &= Q(competition__code__in=comp_codes)
            self.stdout.write(f"Competitions: {', '.join(comp_codes)}")

        # Get finished matches with predictions
        matches = Match.objects.filter(filters).select_related(
            'home_team', 'away_team', 'competition'
        ).prefetch_related('predictions').order_by('utc_date')

        total_matches = matches.count()
        self.stdout.write(f"Total Matches: {total_matches}\n")

        if total_matches == 0:
            self.stdout.write(self.style.WARNING("No matches found for backtesting"))
            return

        # Parse markets
        markets = [m.strip() for m in options['markets'].split(',')]
        self.stdout.write(f"Testing Markets: {', '.join(markets)}\n")

        market_blend = options.get('market_blend', 0.0)
        if market_blend > 0:
            self.stdout.write(f"Market Blend: {market_blend:.0%} market / {1-market_blend:.0%} model\n")

        # Run backtest
        results = self._run_backtest(
            matches=matches,
            markets=markets,
            min_edge=Decimal(str(options['min_edge'])),
            kelly_fraction=Decimal(str(options['kelly_fraction'])),
            initial_bankroll=Decimal(str(options['bankroll'])),
            max_stake=Decimal(str(options['max_stake'])),
            user=user,
            bankroll_obj=bankroll_obj,
            dry_run=options['dry_run'],
            market_blend=market_blend
        )

        # Print results
        self._print_results(results)

    def _run_backtest(self, matches, markets, min_edge, kelly_fraction, initial_bankroll, max_stake, user, bankroll_obj, dry_run, market_blend=0.0):
        """Execute backtest simulation"""
        results = {
            'total_bets': 0,
            'total_won': 0,
            'total_lost': 0,
            'total_void': 0,
            'total_staked': Decimal('0'),
            'total_profit': Decimal('0'),
            'current_bankroll': initial_bankroll,
            'bets_by_market': {},
            'peak_bankroll': initial_bankroll,
            'lowest_bankroll': initial_bankroll,
            'created_bets': []
        }

        matches_with_bets = 0
        matches_without_predictions = 0

        for match in matches:
            # Get prediction for this match
            prediction = match.predictions.first()

            if not prediction:
                matches_without_predictions += 1
                continue

            # Check each market for value bets
            bets_placed = False

            for market in markets:
                bet_info = self._check_value_bet(match, prediction, market, min_edge, market_blend)

                if bet_info:
                    # Calculate stake using Kelly Criterion
                    stake = self._calculate_kelly_stake(
                        model_prob=bet_info['model_prob'],
                        odds=bet_info['odds'],
                        edge=bet_info['edge'],
                        kelly_fraction=kelly_fraction,
                        bankroll=results['current_bankroll'],
                        max_stake=max_stake
                    )

                    if stake > 0:
                        # Determine bet result
                        bet_result = self._determine_bet_result(match, bet_info['bet_type'])

                        # Calculate profit
                        profit = self._calculate_profit(stake, bet_info['odds'], bet_result)

                        # Update results
                        results['total_bets'] += 1
                        results['total_staked'] += stake
                        results['total_profit'] += profit
                        results['current_bankroll'] += profit

                        if bet_result == 'WON':
                            results['total_won'] += 1
                        elif bet_result == 'LOST':
                            results['total_lost'] += 1
                        else:
                            results['total_void'] += 1

                        # Track by market
                        if market not in results['bets_by_market']:
                            results['bets_by_market'][market] = {
                                'count': 0,
                                'won': 0,
                                'staked': Decimal('0'),
                                'profit': Decimal('0')
                            }

                        results['bets_by_market'][market]['count'] += 1
                        if bet_result == 'WON':
                            results['bets_by_market'][market]['won'] += 1
                        results['bets_by_market'][market]['staked'] += stake
                        results['bets_by_market'][market]['profit'] += profit

                        # Track peak/lowest bankroll
                        if results['current_bankroll'] > results['peak_bankroll']:
                            results['peak_bankroll'] = results['current_bankroll']
                        if results['current_bankroll'] < results['lowest_bankroll']:
                            results['lowest_bankroll'] = results['current_bankroll']

                        # Create bet record (if not dry-run)
                        if not dry_run and user:
                            bet = Bet.objects.create(
                                user=user,
                                bankroll=bankroll_obj,
                                match=match,
                                prediction=prediction,
                                bet_type=bet_info['bet_type'],
                                status=bet_result,
                                source='BACKTEST',
                                stake=stake,
                                odds=bet_info['odds'],
                                model_probability=bet_info['model_prob'],
                                implied_probability=bet_info['implied_prob'],
                                edge=bet_info['edge'],
                                kelly_fraction=kelly_fraction,
                                suggested_stake=stake,
                                settled_at=match.utc_date,
                                notes=f"Backtest bet - Edge: {float(bet_info['edge'])*100:.2f}%"
                            )
                            results['created_bets'].append(bet)

                        bets_placed = True

            if bets_placed:
                matches_with_bets += 1

        results['matches_with_bets'] = matches_with_bets
        results['matches_without_predictions'] = matches_without_predictions

        return results

    def _check_value_bet(self, match, prediction, market, min_edge, market_blend=0.0):
        """
        Check if there is a value bet for this match/market using REAL odds.

        Reads odds from MatchOdds (populated by import_leagues from Football-Data CSVs).
        Returns None if no MatchOdds record exists — skips the match rather than
        inventing fictional odds.

        Edge is calculated against the de-vigged (fair) market probability,
        not the raw 1/odds, so the bookmaker margin is properly removed.

        If market_blend > 0, blends model prob with the market's fair probability
        before comparing to the edge threshold. This filters false positives from
        overfitted predictions that the market has already correctly priced.
        """
        # Require real odds — no more fictional defaults
        try:
            mo = match.matchodds
        except MatchOdds.DoesNotExist:
            return None

        bet_type = None
        model_prob = None
        odds = None
        fair_market_prob = None

        if market == '1X2':
            fair_probs = mo.fair_probs_1x2
            if not fair_probs:
                return None  # No odds available

            candidates = [
                ('1X2_HOME', prediction.prob_home, fair_probs['home'],
                 mo.best_1x2('home')),
                ('1X2_DRAW', prediction.prob_draw, fair_probs['draw'],
                 mo.best_1x2('draw')),
                ('1X2_AWAY', prediction.prob_away, fair_probs['away'],
                 mo.best_1x2('away')),
            ]

            best = None
            best_edge = Decimal('0')
            for bt, mp, fmp, raw_odds in candidates:
                if mp is None or fmp is None or raw_odds is None:
                    continue
                # Optional market blend
                blended_mp = Decimal(str(
                    float(mp) * (1 - market_blend) + fmp * market_blend
                ))
                e = blended_mp - Decimal(str(fmp))
                if e >= min_edge and e > best_edge:
                    best_edge = e
                    best = {
                        'bet_type': bt,
                        'model_prob': mp,
                        'odds': Decimal(str(round(raw_odds, 2))),
                        'implied_prob': Decimal(str(round(fmp, 4))),
                        'edge': e,
                    }
            return best

        elif market == 'OVER_25':
            model_prob = prediction.prob_over_25
            if model_prob is None:
                return None
            fair_market_prob = mo.fair_prob_ou25(over=True)
            if fair_market_prob is None:
                return None
            # Best available over 2.5 odds
            raw_odds = pick_best([
                mo.pinnacle_over25, mo.b365_over25, mo.avg_over25, mo.max_over25
            ])
            if raw_odds is None:
                return None
            blended_mp = float(model_prob) * (1 - market_blend) + fair_market_prob * market_blend
            e = Decimal(str(round(blended_mp - fair_market_prob, 4)))
            if e >= min_edge:
                bet_type = 'OVER_25'
                return {
                    'bet_type': bet_type,
                    'model_prob': model_prob,
                    'odds': Decimal(str(round(raw_odds, 2))),
                    'implied_prob': Decimal(str(round(fair_market_prob, 4))),
                    'edge': e,
                }

        elif market == 'BTTS':
            model_prob = prediction.prob_btts
            if model_prob is None:
                return None
            # Football-Data CSVs rarely include BTTS — skip if no odds
            return None

        elif market == 'CORNERS_OVER_95':
            model_prob = prediction.prob_over_95_corners
            if model_prob is None:
                return None
            # Football-Data CSVs do not include corners markets — skip
            return None

        return None

    def _calculate_kelly_stake(self, model_prob, odds, edge, kelly_fraction, bankroll, max_stake):
        """Calculate stake using Kelly Criterion"""
        # Kelly formula: f = (bp - q) / b
        # where b = odds - 1, p = probability of winning, q = probability of losing
        b = odds - 1
        p = model_prob
        q = Decimal('1') - p

        # Full Kelly
        kelly = (b * p - q) / b

        # Apply Kelly fraction
        fractional_kelly = kelly * kelly_fraction

        # Calculate stake
        stake = bankroll * fractional_kelly

        # Apply max stake limit
        if stake > max_stake:
            stake = max_stake

        # Minimum stake of 1.00
        if stake < Decimal('1.00'):
            return Decimal('0')

        return stake.quantize(Decimal('0.01'))

    def _determine_bet_result(self, match, bet_type):
        """Determine bet result based on match outcome"""
        if match.home_score is None or match.away_score is None:
            return 'VOID'

        # 1X2 Bets
        if bet_type == '1X2_HOME':
            return 'WON' if match.result == 'H' else 'LOST'
        elif bet_type == '1X2_DRAW':
            return 'WON' if match.result == 'D' else 'LOST'
        elif bet_type == '1X2_AWAY':
            return 'WON' if match.result == 'A' else 'LOST'

        # Over/Under Goals
        total_goals = match.total_goals
        if bet_type == 'OVER_25':
            return 'WON' if total_goals > 2.5 else 'LOST'
        elif bet_type == 'UNDER_25':
            return 'WON' if total_goals < 2.5 else 'LOST'

        # BTTS
        if bet_type == 'BTTS_YES':
            return 'WON' if match.both_teams_scored else 'LOST'
        elif bet_type == 'BTTS_NO':
            return 'WON' if not match.both_teams_scored else 'LOST'

        # Corners
        if match.corners_home is not None and match.corners_away is not None:
            total_corners = match.corners_home + match.corners_away

            if bet_type == 'CORNERS_OVER_95':
                return 'WON' if total_corners > 9.5 else 'LOST'
            elif bet_type == 'CORNERS_UNDER_95':
                return 'WON' if total_corners < 9.5 else 'LOST'

        return 'VOID'

    def _calculate_profit(self, stake, odds, result):
        """Calculate profit/loss for a bet"""
        if result == 'WON':
            return stake * (odds - 1)
        elif result == 'LOST':
            return -stake
        else:  # VOID or PUSH
            return Decimal('0')

    def _print_results(self, results):
        """Print backtest results"""
        self.stdout.write(self.style.SUCCESS(f"\n{'='*70}"))
        self.stdout.write(self.style.SUCCESS(f"BACKTEST RESULTS"))
        self.stdout.write(self.style.SUCCESS(f"{'='*70}\n"))

        # Overall stats
        self.stdout.write(self.style.HTTP_INFO("OVERALL PERFORMANCE:"))
        self.stdout.write(f"  Total Bets: {results['total_bets']}")
        self.stdout.write(f"  Won: {results['total_won']}")
        self.stdout.write(f"  Lost: {results['total_lost']}")
        self.stdout.write(f"  Void: {results['total_void']}")

        if results['total_bets'] > 0:
            win_rate = (results['total_won'] / results['total_bets']) * 100
            self.stdout.write(f"  Win Rate: {win_rate:.2f}%\n")

            self.stdout.write(f"  Total Staked: €{results['total_staked']:.2f}")

            profit_color = self.style.SUCCESS if results['total_profit'] >= 0 else self.style.ERROR
            self.stdout.write(profit_color(f"  Total Profit: €{results['total_profit']:.2f}"))

            roi = (results['total_profit'] / results['total_staked']) * 100
            roi_color = self.style.SUCCESS if roi >= 0 else self.style.ERROR
            self.stdout.write(roi_color(f"  ROI: {roi:.2f}%\n"))

            # Bankroll stats
            self.stdout.write(self.style.HTTP_INFO("BANKROLL:"))
            self.stdout.write(f"  Initial: €{results['current_bankroll'] - results['total_profit']:.2f}")

            final_color = self.style.SUCCESS if results['current_bankroll'] >= (results['current_bankroll'] - results['total_profit']) else self.style.ERROR
            self.stdout.write(final_color(f"  Final: €{results['current_bankroll']:.2f}"))

            self.stdout.write(self.style.SUCCESS(f"  Peak: €{results['peak_bankroll']:.2f}"))
            self.stdout.write(self.style.WARNING(f"  Lowest: €{results['lowest_bankroll']:.2f}\n"))

            # By market
            if results['bets_by_market']:
                self.stdout.write(self.style.HTTP_INFO("PERFORMANCE BY MARKET:"))
                for market, stats in results['bets_by_market'].items():
                    market_win_rate = (stats['won'] / stats['count']) * 100 if stats['count'] > 0 else 0
                    market_roi = (stats['profit'] / stats['staked']) * 100 if stats['staked'] > 0 else 0

                    self.stdout.write(f"\n  {market}:")
                    self.stdout.write(f"    Bets: {stats['count']} | Win Rate: {market_win_rate:.1f}%")
                    self.stdout.write(f"    Staked: €{stats['staked']:.2f}")

                    profit_color = self.style.SUCCESS if stats['profit'] >= 0 else self.style.ERROR
                    self.stdout.write(profit_color(f"    Profit: €{stats['profit']:.2f} | ROI: {market_roi:.2f}%"))

        self.stdout.write(f"\n  Matches with predictions: {results.get('matches_with_bets', 0)}")
        self.stdout.write(f"  Matches without predictions: {results.get('matches_without_predictions', 0)}")

        if results['created_bets']:
            self.stdout.write(self.style.SUCCESS(f"\n✓ Created {len(results['created_bets'])} backtest bet records"))

        self.stdout.write(self.style.SUCCESS(f"\n{'='*70}\n"))

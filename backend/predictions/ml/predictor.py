"""
Predictor mejorado con XGBoost, LightGBM y calibración de probabilidades
para mayor acierto en las predicciones (Django ORM)
"""

import numpy as np
import pandas as pd
from typing import Dict, List, Tuple
from datetime import datetime
import pickle

from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.model_selection import cross_val_score
from sklearn.metrics import accuracy_score, log_loss, brier_score_loss, mean_absolute_error, r2_score
from sklearn.calibration import CalibratedClassifierCV
from sklearn.preprocessing import StandardScaler

# Modelos más potentes
try:
    import xgboost as xgb
    XGBOOST_AVAILABLE = True
except ImportError:
    XGBOOST_AVAILABLE = False
    print("[WARNING] XGBoost no disponible. Instalar con: pip install xgboost")

try:
    import lightgbm as lgb
    LIGHTGBM_AVAILABLE = True
except ImportError:
    LIGHTGBM_AVAILABLE = False
    print("[WARNING] LightGBM no disponible. Instalar con: pip install lightgbm")

from predictions.models import Match
from predictions.ml.enhanced_features import EnhancedFeatureEngineer
from predictions.ml.poisson import DixonColesModel
from scipy.stats import norm


def ranked_probability_score(y_true, y_pred_probs):
    """
    Ranked Probability Score (RPS) for ordinal outcomes (H/D/A)
    Better than Brier Score for match result predictions.

    Lower is better. Range: 0-1

    References:
        - Constantinou & Fenton (2012): "Solving the problem of inadequate scoring rules"
        - Used in football forecasting research

    Args:
        y_true: True class labels (0=H, 1=D, 2=A)
        y_pred_probs: Predicted probabilities array shape (n_samples, 3)

    Returns:
        Mean RPS score
    """
    n_samples = len(y_true)
    rps_scores = []

    for i in range(n_samples):
        # Convert true label to one-hot
        true_one_hot = np.zeros(3)
        true_one_hot[int(y_true[i])] = 1

        # Cumulative probabilities
        cumulative_pred = np.cumsum(y_pred_probs[i])
        cumulative_true = np.cumsum(true_one_hot)

        # RPS = sum of squared differences of cumulative distributions
        rps = np.sum((cumulative_pred - cumulative_true) ** 2)
        rps_scores.append(rps)

    return np.mean(rps_scores)


class EnhancedPredictor:
    """Predictor mejorado con modelos potentes y calibración"""

    # Features OPTIMIZADOS - 45 features totales (33 originales + 12 ELO)
    # Ratio: 8,637 partidos / 45 features = 192 partidos por feature (OPTIMAL)
    ENHANCED_FEATURE_COLUMNS = [
        # === GRUPO 0: ELO RATINGS - CRITICAL (12 features, ~25% importance) ===
        # Sistema dual: Persistente (evoluciona año tras año) + Temporada (resetea cada año)
        'home_elo_persistent',           # Rating Elo global del local
        'away_elo_persistent',           # Rating Elo global del visitante
        'elo_diff_persistent',           # Diferencia Elo global (home - away)
        'elo_expected_home_persistent',  # Probabilidad victoria local (Elo global)
        'elo_momentum_home_persistent',  # Momentum Elo global del local
        'elo_momentum_away_persistent',  # Momentum Elo global del visitante

        'home_elo_season',               # Rating Elo de temporada del local
        'away_elo_season',               # Rating Elo de temporada del visitante
        'elo_diff_season',               # Diferencia Elo de temporada (home - away)
        'elo_expected_home_season',      # Probabilidad victoria local (Elo temporada)
        'elo_momentum_home_season',      # Momentum Elo temporada del local
        'elo_momentum_away_season',      # Momentum Elo temporada del visitante

        # === GRUPO 1: FORMA RECIENTE - Últimos 5 partidos (8 features) ===
        # Captura momentum actual sin importar venue
        'home_form_points',         # Puntos promedio últimos 5
        'home_form_gf',             # Goles a favor últimos 5
        'home_form_ga',             # Goles en contra últimos 5
        'home_form_win_rate',       # % victorias últimos 5
        'away_form_points',
        'away_form_gf',
        'away_form_ga',
        'away_form_win_rate',

        # === GRUPO 3: FORMA POR VENUE - Últimos partidos en casa/fuera (6 features) ===
        # Combina forma reciente + venue effect
        'home_at_home_points',      # Puntos en casa (últimos partidos)
        'home_at_home_gf',
        'home_at_home_ga',
        'away_at_away_points',      # Puntos fuera (últimos partidos)
        'away_at_away_gf',
        'away_at_away_ga',

        # === GRUPO 4: TEMPORADA POR VENUE (10 features) ===
        # Rendimiento de toda la temporada separado por casa/fuera
        # MÁS específico que stats generales
        'home_season_home_ppg',     # PPG del local jugando en casa
        'home_season_home_avg_gf',  # Goles a favor en casa
        'home_season_home_avg_ga',  # Goles en contra en casa
        'home_season_home_btts_rate',  # BTTS rate en casa
        'home_season_home_over25_rate',  # Over 2.5 rate en casa
        'away_season_away_ppg',     # PPG del visitante jugando fuera
        'away_season_away_avg_gf',
        'away_season_away_avg_ga',
        'away_season_away_btts_rate',
        'away_season_away_over25_rate',

        # === GRUPO 5: HEAD-TO-HEAD (4 features) ===
        # Historial directo entre equipos
        'h2h_matches',              # Número de enfrentamientos
        'h2h_home_win_rate',        # % victorias del local en H2H
        'h2h_btts_rate',            # BTTS rate en enfrentamientos directos
        'h2h_over25_rate',          # Over 2.5 rate en enfrentamientos directos

        # === GRUPO 6: CORNERS/SHOTS (4 features) ===
        # Para modelos específicos de corners y shots
        'home_avg_corners',
        'away_avg_corners',
        'home_avg_shots',
        'away_avg_shots',

        # === GRUPO 7: EXPECTED GOALS (1 feature) ===
        # Combinación de ataque y defensa para Over/Under
        'expected_total_goals',     # (home_gf + away_ga + away_gf + home_ga) / 2
    ]

    def __init__(self):
        self.fe = EnhancedFeatureEngineer()

        # Poisson baseline model for ensemble
        self.poisson_model = DixonColesModel(home_advantage=1.3, rho=-0.13)

        # Ensemble weights (can be tuned)
        self.ensemble_weights = {
            'result': {'ml': 0.70, 'poisson': 0.30},  # 70% ML, 30% Poisson for match winner
            'over_25': {'ml': 0.70, 'poisson': 0.30},  # 70% ML, 30% Poisson for O/U
            'btts': {'ml': 0.40, 'poisson': 0.60},     # 60% Poisson for BTTS (more reliable)
        }

        # Modelos principales
        self.models = {
            'result': None,  # H/D/A
            'over_25': None,  # Over 2.5
            'btts': None,  # Both teams to score
            # Asian Handicap (NEW)
            'goal_difference': None,  # Regression: home_goals - away_goals
            # Corners
            'total_corners': None,  # Total de corners (regresión)
            'over_95_corners': None,  # Over 9.5 corners
            'over_105_corners': None,  # Over 10.5 corners
            # Tiros
            'total_shots': None,  # Total de tiros (regresión)
            'total_shots_on_target': None,  # Total de tiros a puerta (regresión)
        }

        self.scalers = {}
        self.stats = {
            'avg_total_goals': 2.7,
        }

    def prepare_data(self, training_data: List[Dict]) -> Tuple:
        """Preparar datos para entrenamiento con TIME-BASED ORDERING"""
        df = pd.DataFrame(training_data)
        df = df[df['result'].notna()]

        # CRITICAL: Sort by date to preserve temporal ordering
        # This prevents data leakage (training on future, testing on past)
        if 'utc_date' in df.columns:
            df = df.sort_values('utc_date').reset_index(drop=True)
        elif 'match_date' in df.columns:
            df = df.sort_values('match_date').reset_index(drop=True)

        # Features
        X = df[self.ENHANCED_FEATURE_COLUMNS].fillna(0).values

        # Targets
        result_map = {'H': 0, 'D': 1, 'A': 2}
        y_result = df['result'].map(result_map).values
        y_over25 = (df['total_goals'] > 2.5).astype(int).values
        y_btts = df['btts'].values

        # Goal difference for Asian Handicap
        df['goal_difference'] = df['home_goals'].fillna(0) - df['away_goals'].fillna(0)
        y_goal_diff = df['goal_difference'].values

        # Corners (calcular total de corners)
        df['total_corners'] = df['corners_home'].fillna(0) + df['corners_away'].fillna(0)
        y_total_corners = df['total_corners'].values
        y_over_95_corners = (df['total_corners'] > 9.5).astype(int).values
        y_over_105_corners = (df['total_corners'] > 10.5).astype(int).values

        # Tiros
        df['total_shots'] = df['shots_home'].fillna(0) + df['shots_away'].fillna(0)
        y_total_shots = df['total_shots'].values

        # Tiros a puerta
        df['total_shots_on_target'] = df['shots_on_target_home'].fillna(0) + df['shots_on_target_away'].fillna(0)
        y_total_shots_on_target = df['total_shots_on_target'].values

        return (X, y_result, y_over25, y_btts, y_goal_diff,
                y_total_corners, y_over_95_corners, y_over_105_corners,
                y_total_shots, y_total_shots_on_target, df)

    def train_ensemble_result_model(self, X_train, y_train, X_test, y_test):
        """Entrenar modelo de resultado con ensemble de RF + XGB + LGB"""

        print("\nEntrenando modelos de RESULTADO...")
        print("-" * 70)

        models = {}
        scores = {}

        # 1. Random Forest (con mejores hiperparámetros)
        print("1. Random Forest...")
        rf_model = RandomForestClassifier(
            n_estimators=300,  # Más árboles
            max_depth=20,  # Mayor profundidad
            min_samples_split=10,  # Evitar overfitting
            min_samples_leaf=4,  # Evitar hojas muy pequeñas
            max_features='sqrt',
            max_samples=0.9,  # Bootstrap con 90% de datos
            random_state=42,
            n_jobs=-1
        )
        rf_model.fit(X_train, y_train)
        y_pred = rf_model.predict(X_test)
        rf_acc = accuracy_score(y_test, y_pred)
        scores['RandomForest'] = rf_acc
        models['rf'] = rf_model
        print(f"   Accuracy: {rf_acc:.4f}")

        # 2. XGBoost (si está disponible) - Hiperparámetros optimizados
        if XGBOOST_AVAILABLE:
            print("2. XGBoost...")
            xgb_model = xgb.XGBClassifier(
                n_estimators=300,
                max_depth=6,  # Menor profundidad para evitar overfitting
                learning_rate=0.05,  # Learning rate más bajo
                subsample=0.85,
                colsample_bytree=0.85,
                gamma=0.1,  # Regularización
                min_child_weight=3,
                reg_alpha=0.1,  # L1 regularization
                reg_lambda=1.0,  # L2 regularization
                random_state=42,
                n_jobs=-1,
                eval_metric='mlogloss'
            )
            xgb_model.fit(X_train, y_train)
            y_pred = xgb_model.predict(X_test)
            xgb_acc = accuracy_score(y_test, y_pred)
            scores['XGBoost'] = xgb_acc
            models['xgb'] = xgb_model
            print(f"   Accuracy: {xgb_acc:.4f}")

        # 3. LightGBM (si está disponible) - Hiperparámetros optimizados
        if LIGHTGBM_AVAILABLE:
            print("3. LightGBM...")
            lgb_model = lgb.LGBMClassifier(
                n_estimators=300,
                max_depth=7,
                learning_rate=0.05,
                num_leaves=50,  # Más hojas para capturar complejidad
                subsample=0.85,
                subsample_freq=1,
                colsample_bytree=0.85,
                min_child_samples=20,  # Evitar overfitting
                reg_alpha=0.1,  # L1 regularization
                reg_lambda=1.0,  # L2 regularization
                random_state=42,
                n_jobs=-1,
                verbose=-1
            )
            lgb_model.fit(X_train, y_train)
            y_pred = lgb_model.predict(X_test)
            lgb_acc = accuracy_score(y_test, y_pred)
            scores['LightGBM'] = lgb_acc
            models['lgb'] = lgb_model
            print(f"   Accuracy: {lgb_acc:.4f}")

        # Seleccionar mejor modelo
        best_name = max(scores, key=scores.get)
        model_mapping = {
            'RandomForest': 'rf',
            'XGBoost': 'xgb',
            'LightGBM': 'lgb'
        }
        best_model = models[model_mapping[best_name]]

        print(f"\n   Mejor modelo: {best_name} ({scores[best_name]:.4f})")

        # Calibrar probabilidades del mejor modelo
        print("\n4. Calibrando probabilidades...")
        calibrated_model = CalibratedClassifierCV(
            best_model,
            method='isotonic',  # Mejor que sigmoid para más datos
            cv=3
        )
        calibrated_model.fit(X_train, y_train)

        # Evaluar calibración con MÚLTIPLES MÉTRICAS
        y_pred_proba = calibrated_model.predict_proba(X_test)
        y_pred = calibrated_model.predict(X_test)

        cal_acc = accuracy_score(y_test, y_pred)
        cal_logloss = log_loss(y_test, y_pred_proba)
        cal_rps = ranked_probability_score(y_test, y_pred_proba)

        # Brier score (multi-class)
        from sklearn.preprocessing import label_binarize
        y_test_binarized = label_binarize(y_test, classes=[0, 1, 2])
        cal_brier = np.mean([brier_score_loss(y_test_binarized[:, i], y_pred_proba[:, i])
                            for i in range(3)])

        print(f"   Calibrated Accuracy: {cal_acc:.4f} ({cal_acc*100:.1f}%)")
        print(f"   Log Loss: {cal_logloss:.4f} (lower is better)")
        print(f"   RPS (Ranked Probability): {cal_rps:.4f} (lower is better, <0.20 is good)")
        print(f"   Brier Score: {cal_brier:.4f} (lower is better)")

        return calibrated_model, {'accuracy': cal_acc, 'log_loss': cal_logloss, 'rps': cal_rps, 'brier': cal_brier}

    def train_binary_model(self, X_train, y_train, X_test, y_test, model_name: str):
        """Entrenar modelo binario (Over/Under, BTTS) con ensemble"""

        print(f"\nEntrenando modelos de {model_name.upper()}...")
        print("-" * 70)

        models = {}
        scores = {}

        # Random Forest
        rf_model = RandomForestClassifier(
            n_estimators=200,
            max_depth=12,
            min_samples_split=5,
            random_state=42,
            n_jobs=-1
        )
        rf_model.fit(X_train, y_train)
        y_pred = rf_model.predict(X_test)
        rf_acc = accuracy_score(y_test, y_pred)
        scores['RandomForest'] = rf_acc
        models['rf'] = rf_model

        # XGBoost
        if XGBOOST_AVAILABLE:
            xgb_model = xgb.XGBClassifier(
                n_estimators=200,
                max_depth=8,
                learning_rate=0.1,
                subsample=0.8,
                random_state=42,
                n_jobs=-1,
                eval_metric='logloss'
            )
            xgb_model.fit(X_train, y_train)
            y_pred = xgb_model.predict(X_test)
            xgb_acc = accuracy_score(y_test, y_pred)
            scores['XGBoost'] = xgb_acc
            models['xgb'] = xgb_model

        # LightGBM
        if LIGHTGBM_AVAILABLE:
            lgb_model = lgb.LGBMClassifier(
                n_estimators=200,
                max_depth=8,
                learning_rate=0.1,
                random_state=42,
                n_jobs=-1,
                verbose=-1
            )
            lgb_model.fit(X_train, y_train)
            y_pred = lgb_model.predict(X_test)
            lgb_acc = accuracy_score(y_test, y_pred)
            scores['LightGBM'] = lgb_acc
            models['lgb'] = lgb_model

        # Mejor modelo
        best_name = max(scores, key=scores.get)
        model_mapping = {
            'RandomForest': 'rf',
            'XGBoost': 'xgb',
            'LightGBM': 'lgb'
        }
        best_model = models[model_mapping[best_name]]

        print(f"   {best_name}: {scores[best_name]:.4f} <- Mejor")

        # Calibrar
        calibrated_model = CalibratedClassifierCV(best_model, method='isotonic', cv=3)
        calibrated_model.fit(X_train, y_train)

        y_pred = calibrated_model.predict(X_test)
        y_pred_proba = calibrated_model.predict_proba(X_test)

        cal_acc = accuracy_score(y_test, y_pred)
        cal_logloss = log_loss(y_test, y_pred_proba)
        cal_brier = brier_score_loss(y_test, y_pred_proba[:, 1])

        print(f"   Calibrated Accuracy: {cal_acc:.4f} ({cal_acc*100:.1f}%)")
        print(f"   Log Loss: {cal_logloss:.4f}")
        print(f"   Brier Score: {cal_brier:.4f} (lower is better, <0.22 is good)")

        return calibrated_model, {'accuracy': cal_acc, 'log_loss': cal_logloss, 'brier': cal_brier}

    def train_regression_model(self, X_train, y_train, X_test, y_test, model_name: str):
        """Entrenar modelo de regresión para predecir totales"""

        print(f"\nEntrenando modelo de {model_name.upper()}...")
        print("-" * 70)

        models = {}
        scores = {}

        # Random Forest Regressor
        rf_model = RandomForestRegressor(
            n_estimators=200,
            max_depth=12,
            min_samples_split=5,
            random_state=42,
            n_jobs=-1
        )
        rf_model.fit(X_train, y_train)
        y_pred = rf_model.predict(X_test)
        rf_mae = mean_absolute_error(y_test, y_pred)
        rf_r2 = r2_score(y_test, y_pred)
        scores['RandomForest'] = rf_r2
        models['rf'] = rf_model

        # XGBoost Regressor
        if XGBOOST_AVAILABLE:
            xgb_model = xgb.XGBRegressor(
                n_estimators=200,
                max_depth=8,
                learning_rate=0.1,
                subsample=0.8,
                random_state=42,
                n_jobs=-1
            )
            xgb_model.fit(X_train, y_train)
            y_pred = xgb_model.predict(X_test)
            xgb_mae = mean_absolute_error(y_test, y_pred)
            xgb_r2 = r2_score(y_test, y_pred)
            scores['XGBoost'] = xgb_r2
            models['xgb'] = xgb_model

        # LightGBM Regressor
        if LIGHTGBM_AVAILABLE:
            lgb_model = lgb.LGBMRegressor(
                n_estimators=200,
                max_depth=8,
                learning_rate=0.1,
                random_state=42,
                n_jobs=-1,
                verbose=-1
            )
            lgb_model.fit(X_train, y_train)
            y_pred = lgb_model.predict(X_test)
            lgb_mae = mean_absolute_error(y_test, y_pred)
            lgb_r2 = r2_score(y_test, y_pred)
            scores['LightGBM'] = lgb_r2
            models['lgb'] = lgb_model

        # Mejor modelo
        best_name = max(scores, key=scores.get)
        model_mapping = {
            'RandomForest': 'rf',
            'XGBoost': 'xgb',
            'LightGBM': 'lgb'
        }
        best_model = models[model_mapping[best_name]]
        y_pred = best_model.predict(X_test)
        mae = mean_absolute_error(y_test, y_pred)
        r2 = scores[best_name]

        print(f"   {best_name}: MAE={mae:.2f}, R2={r2:.4f} <- Mejor")

        return best_model, mae

    def train(self, competitions: List[str], seasons: List[int], test_size: float = 0.2):
        """Entrenar todos los modelos con features mejorados"""

        print("="*70)
        print("ENTRENAMIENTO CON MODELOS MEJORADOS")
        print("="*70)
        print(f"Competiciones: {competitions}")
        print(f"Temporadas: {seasons}")
        print(f"Features: {len(self.ENHANCED_FEATURE_COLUMNS)}")
        print()

        # Cargar datos
        all_data = []
        for comp in competitions:
            data = self.fe.generate_enhanced_training_data(comp, seasons)
            all_data.extend(data)

        print(f"\nTotal partidos: {len(all_data)}")

        # Preparar
        (X, y_result, y_over25, y_btts, y_goal_diff,
         y_total_corners, y_over_95_corners, y_over_105_corners,
         y_total_shots, y_total_shots_on_target, df) = self.prepare_data(all_data)

        # TIME-BASED SPLIT (CRITICAL FIX)
        # Train on first 80%, test on last 20% (chronologically)
        # This simulates real trading: can't train on future data
        split_idx = int(len(X) * (1 - test_size))

        X_train, X_test = X[:split_idx], X[split_idx:]
        y_result_train, y_result_test = y_result[:split_idx], y_result[split_idx:]
        y_over25_train, y_over25_test = y_over25[:split_idx], y_over25[split_idx:]
        y_btts_train, y_btts_test = y_btts[:split_idx], y_btts[split_idx:]
        y_goal_diff_train, y_goal_diff_test = y_goal_diff[:split_idx], y_goal_diff[split_idx:]

        # Corners
        y_total_corners_train, y_total_corners_test = y_total_corners[:split_idx], y_total_corners[split_idx:]
        y_over_95_corners_train, y_over_95_corners_test = y_over_95_corners[:split_idx], y_over_95_corners[split_idx:]
        y_over_105_corners_train, y_over_105_corners_test = y_over_105_corners[:split_idx], y_over_105_corners[split_idx:]

        # Tiros
        y_total_shots_train, y_total_shots_test = y_total_shots[:split_idx], y_total_shots[split_idx:]
        y_total_shots_on_target_train, y_total_shots_on_target_test = y_total_shots_on_target[:split_idx], y_total_shots_on_target[split_idx:]

        # Show date ranges for transparency
        if len(df) > 0 and 'utc_date' in df.columns:
            train_dates = df.iloc[:split_idx]['utc_date']
            test_dates = df.iloc[split_idx:]['utc_date']
            print(f"Train period: {train_dates.min()} to {train_dates.max()}")
            print(f"Test period: {test_dates.min()} to {test_dates.max()}")

        print(f"Train: {len(X_train)}, Test: {len(X_test)}")

        # Training window metadata for the model_store sidecar (compare_models
        # uses this to guard against comparing metrics from different splits).
        # Uses 'match_date' since that's the column prepare_data actually sorts
        # by -- 'utc_date' is never present in the generated training rows.
        date_col = df['match_date'] if 'match_date' in df.columns else None
        train_dates_md = date_col.iloc[:split_idx] if date_col is not None else None
        test_dates_md = date_col.iloc[split_idx:] if date_col is not None else None
        self.training_window = {
            'competitions': competitions,
            'seasons': seasons,
            'train_start': str(train_dates_md.min()) if train_dates_md is not None and len(train_dates_md) else None,
            'train_end': str(train_dates_md.max()) if train_dates_md is not None and len(train_dates_md) else None,
            'test_start': str(test_dates_md.min()) if test_dates_md is not None and len(test_dates_md) else None,
            'test_end': str(test_dates_md.max()) if test_dates_md is not None and len(test_dates_md) else None,
            'n_train': len(X_train),
            'n_test': len(X_test),
        }

        # Entrenar modelos
        results = {}

        # 1. RESULTADO
        self.models['result'], result_metrics = self.train_ensemble_result_model(
            X_train, y_result_train, X_test, y_result_test
        )
        results['result'] = result_metrics

        # 2. OVER 2.5
        self.models['over_25'], over25_metrics = self.train_binary_model(
            X_train, y_over25_train, X_test, y_over25_test, 'Over 2.5'
        )
        results['over_25'] = over25_metrics

        # 3. BTTS
        self.models['btts'], btts_metrics = self.train_binary_model(
            X_train, y_btts_train, X_test, y_btts_test, 'BTTS'
        )
        results['btts'] = btts_metrics

        # 4. GOAL DIFFERENCE (Asian Handicap - Regression)
        self.models['goal_difference'], mae_gd = self.train_regression_model(
            X_train, y_goal_diff_train, X_test, y_goal_diff_test, 'Goal Difference (Handicap)'
        )
        results['goal_difference'] = mae_gd

        # 5. TOTAL CORNERS (Regresión)
        self.models['total_corners'], mae = self.train_regression_model(
            X_train, y_total_corners_train, X_test, y_total_corners_test, 'Total Corners'
        )
        results['total_corners'] = mae

        # 6. OVER 9.5 CORNERS
        self.models['over_95_corners'], over95_metrics = self.train_binary_model(
            X_train, y_over_95_corners_train, X_test, y_over_95_corners_test, 'Over 9.5 Corners'
        )
        results['over_95_corners'] = over95_metrics

        # 7. OVER 10.5 CORNERS
        self.models['over_105_corners'], over105_metrics = self.train_binary_model(
            X_train, y_over_105_corners_train, X_test, y_over_105_corners_test, 'Over 10.5 Corners'
        )
        results['over_105_corners'] = over105_metrics

        # 8. TOTAL TIROS (Regresión)
        self.models['total_shots'], mae = self.train_regression_model(
            X_train, y_total_shots_train, X_test, y_total_shots_test, 'Total Shots'
        )
        results['total_shots'] = mae

        # 9. TOTAL TIROS A PUERTA (Regresión)
        self.models['total_shots_on_target'], mae = self.train_regression_model(
            X_train, y_total_shots_on_target_train, X_test, y_total_shots_on_target_test, 'Total Shots on Target'
        )
        results['total_shots_on_target'] = mae

        # Estadísticas
        self.stats['avg_total_goals'] = df['total_goals'].mean()
        self.stats['avg_total_corners'] = df['total_corners'].mean()
        self.stats['avg_total_shots'] = df['total_shots'].mean()
        self.stats['avg_total_shots_on_target'] = df['total_shots_on_target'].mean()

        # Resumen
        print("\n" + "="*80)
        print("RESUMEN DE ENTRENAMIENTO - MÉTRICAS COMPLETAS")
        print("="*80)

        # Modelos de clasificación - Mostrar todas las métricas
        classification_models = ['result', 'over_25', 'btts', 'over_95_corners', 'over_105_corners']
        print("\nCLASIFICACIÓN:")
        print(f"{'Model':<25} {'Accuracy':<12} {'Log Loss':<12} {'Brier':<12} {'RPS':<12}")
        print("-" * 80)

        for model_name in classification_models:
            if model_name in results:
                metric = results[model_name]
                if isinstance(metric, dict):
                    acc = metric.get('accuracy', 0)
                    logloss = metric.get('log_loss', 0)
                    brier = metric.get('brier', 0)
                    rps = metric.get('rps', 0) if 'rps' in metric else 0
                    print(f"{model_name:<25} {acc:.4f} ({acc*100:4.1f}%)  {logloss:<12.4f} {brier:<12.4f} {rps:<12.4f}")
                else:
                    # Legacy format (just accuracy)
                    print(f"{model_name:<25} {metric:.4f} ({metric*100:4.1f}%)")

        print("\n📊 Interpretación de métricas:")
        print("  • Accuracy: % de predicciones correctas (mayor es mejor)")
        print("  • Log Loss: Penaliza predicciones confiadas incorrectas (menor es mejor, <0.95 excelente)")
        print("  • Brier: Calibración de probabilidades (menor es mejor, <0.22 bueno)")
        print("  • RPS: Para resultados ordinales H/D/A (menor es mejor, <0.20 excelente)")

        # Modelos de regresión (MAE)
        regression_models = ['goal_difference', 'total_corners', 'total_shots', 'total_shots_on_target']
        print("\n\nREGRESIÓN (MAE - Error Absoluto Medio):")
        print(f"{'Model':<35} {'MAE':<10} {'Purpose':<30}")
        print("-" * 80)
        purposes = {
            'goal_difference': 'Asian Handicap betting',
            'total_corners': 'Corners O/U markets',
            'total_shots': 'Shots totals',
            'total_shots_on_target': 'Shots on target totals'
        }
        for model_name in regression_models:
            if model_name in results:
                metric = results[model_name]
                purpose = purposes.get(model_name, '')
                print(f"{model_name:<35} {metric:.2f}      {purpose}")

        # Estadísticas
        print("\nESTADISTICAS PROMEDIO:")
        print(f"  Goles:                    {self.stats['avg_total_goals']:.2f}")
        print(f"  Corners:                  {self.stats['avg_total_corners']:.2f}")
        print(f"  Tiros:                    {self.stats['avg_total_shots']:.2f}")
        print(f"  Tiros a puerta:           {self.stats['avg_total_shots_on_target']:.2f}")

        self.training_results = results

        return results

    def goal_diff_to_handicap_probs(self, predicted_goal_diff: float,
                                    std_dev: float = 1.4) -> Dict[str, Dict[str, float]]:
        """
        Convert predicted goal difference to Asian Handicap probabilities.

        Uses normal distribution assumption for goal difference.
        Historical data shows std_dev ~1.4 goals for football matches.

        Args:
            predicted_goal_diff: Predicted home_goals - away_goals (e.g., 0.8)
            std_dev: Standard deviation of goal difference (default: 1.4)

        Returns:
            Dictionary with handicap probabilities for common lines:
            {
                'home_minus_05': {'home': 0.72, 'away': 0.28},  # Home -0.5
                'home_minus_15': {'home': 0.52, 'away': 0.48},  # Home -1.5
                'away_plus_05': {'home': 0.72, 'away': 0.28},  # Away +0.5 (same as Home -0.5)
                ...
            }

        Example:
            >>> probs = goal_diff_to_handicap_probs(0.8)
            >>> print(f"Home -0.5: {probs['home_minus_05']['home']:.1%}")
            Home -0.5: 72.0%  # Home team wins with 0.5 handicap
        """
        # Calculate probabilities using cumulative distribution function
        handicaps = {}

        # Home handicaps (negative means home must win by more)
        # Home -0.5: Home must win
        handicaps['home_minus_05'] = {
            'home': float(1 - norm.cdf(0, predicted_goal_diff, std_dev)),
            'away': float(norm.cdf(0, predicted_goal_diff, std_dev))
        }

        # Home -1.5: Home must win by 2+
        handicaps['home_minus_15'] = {
            'home': float(1 - norm.cdf(1, predicted_goal_diff, std_dev)),
            'away': float(norm.cdf(1, predicted_goal_diff, std_dev))
        }

        # Home -2.5: Home must win by 3+
        handicaps['home_minus_25'] = {
            'home': float(1 - norm.cdf(2, predicted_goal_diff, std_dev)),
            'away': float(norm.cdf(2, predicted_goal_diff, std_dev))
        }

        # Away handicaps (positive means away gets advantage)
        # Away +0.5: Away wins or draws
        handicaps['away_plus_05'] = {
            'home': float(norm.cdf(0, predicted_goal_diff, std_dev)),
            'away': float(1 - norm.cdf(0, predicted_goal_diff, std_dev))
        }

        # Away +1.5: Away loses by 1 or less (includes wins and draws)
        handicaps['away_plus_15'] = {
            'home': float(norm.cdf(1, predicted_goal_diff, std_dev)),
            'away': float(1 - norm.cdf(1, predicted_goal_diff, std_dev))
        }

        # Away +2.5: Away loses by 2 or less
        handicaps['away_plus_25'] = {
            'home': float(norm.cdf(2, predicted_goal_diff, std_dev)),
            'away': float(1 - norm.cdf(2, predicted_goal_diff, std_dev))
        }

        # European Handicap: Home -1 (half stake refund on draw)
        # P(home wins by 2+) + 0.5 * P(home wins by 1)
        prob_win_by_2_plus = 1 - norm.cdf(1.5, predicted_goal_diff, std_dev)
        prob_win_by_1 = norm.cdf(1.5, predicted_goal_diff, std_dev) - norm.cdf(0.5, predicted_goal_diff, std_dev)
        handicaps['euro_home_minus_1'] = {
            'home': float(prob_win_by_2_plus + 0.5 * prob_win_by_1),
            'push': float(prob_win_by_1),  # Stake returned
            'away': float(norm.cdf(0.5, predicted_goal_diff, std_dev))
        }

        return handicaps

    def estimate_match_xg(self, home_team_id: int, away_team_id: int,
                          competition_id: int, season: int, match_date: datetime,
                          features: Dict = None) -> tuple:
        """
        Estimate expected goals (xG) for both teams.

        Uses recent match statistics preferring xG when available,
        falling back to actual goals. Adjusts for venue (home/away).

        Args:
            home_team_id: Home team ID
            away_team_id: Away team ID
            competition_id: Competition ID
            season: Season year
            match_date: Match date (to prevent data leakage)
            features: Optional pre-calculated features dict

        Returns:
            Tuple (home_xg, away_xg) estimated for this match
        """
        # If features provided, use them for faster estimation
        if features:
            # Estimate from form features
            home_gf = features.get('home_form_gf', 1.4)
            home_ga = features.get('home_form_ga', 1.4)
            away_gf = features.get('away_form_gf', 1.4)
            away_ga = features.get('away_form_ga', 1.4)

            # Home team xG = (home attack + away defense weakness) / 2
            home_xg = (home_gf + away_ga) / 2.0

            # Away team xG = (away attack + home defense weakness) / 2
            away_xg = (away_gf + home_ga) / 2.0

        else:
            # Fallback: query recent matches
            from predictions.models import Match as MatchModel
            from django.db.models import Q

            n_matches = 10

            # Home team at home
            home_matches = MatchModel.objects.filter(
                home_team_id=home_team_id,
                competition_id=competition_id,
                season=season,
                status='FINISHED',
                utc_date__lt=match_date
            ).order_by('-utc_date')[:n_matches]

            home_gf_list = []
            home_ga_list = []
            for m in home_matches:
                xg_for = m.home_xg if m.home_xg is not None else (m.home_score or 0)
                xg_against = m.away_xg if m.away_xg is not None else (m.away_score or 0)
                home_gf_list.append(xg_for)
                home_ga_list.append(xg_against)

            # Away team away
            away_matches = MatchModel.objects.filter(
                away_team_id=away_team_id,
                competition_id=competition_id,
                season=season,
                status='FINISHED',
                utc_date__lt=match_date
            ).order_by('-utc_date')[:n_matches]

            away_gf_list = []
            away_ga_list = []
            for m in away_matches:
                xg_for = m.away_xg if m.away_xg is not None else (m.away_score or 0)
                xg_against = m.home_xg if m.home_xg is not None else (m.home_score or 0)
                away_gf_list.append(xg_for)
                away_ga_list.append(xg_against)

            home_gf = np.mean(home_gf_list) if home_gf_list else 1.4
            home_ga = np.mean(home_ga_list) if home_ga_list else 1.4
            away_gf = np.mean(away_gf_list) if away_gf_list else 1.4
            away_ga = np.mean(away_ga_list) if away_ga_list else 1.4

            home_xg = (home_gf + away_ga) / 2.0
            away_xg = (away_gf + home_ga) / 2.0

        # Sanity bounds (extremely rare to have xG < 0.3 or > 3.5)
        home_xg = np.clip(home_xg, 0.3, 3.5)
        away_xg = np.clip(away_xg, 0.3, 3.5)

        return (float(home_xg), float(away_xg))

    def predict_match(self, home_team_id: int, away_team_id: int,
                     match_date: datetime, competition_id: int, season: int,
                     use_ensemble: bool = True) -> Dict:
        """
        Generate predictions for a match using ML models.

        Args:
            home_team_id: Home team ID
            away_team_id: Away team ID
            match_date: Match date
            competition_id: Competition ID
            season: Season year
            use_ensemble: If True, ensemble ML with Poisson baseline (RECOMMENDED)

        Returns:
            Dictionary with predictions for all markets
        """
        # Crear match temporal
        temp_match = Match(
            home_team_id=home_team_id,
            away_team_id=away_team_id,
            utc_date=match_date,
            competition_id=competition_id,
            season=season,
            status='SCHEDULED'
        )

        # Calcular features mejorados
        features = self.fe.calculate_enhanced_features(temp_match)

        # Preparar input
        X = np.array([[features.get(col, 0) for col in self.ENHANCED_FEATURE_COLUMNS]])

        predictions = {}

        # Estimate xG for Poisson ensemble
        home_xg, away_xg = self.estimate_match_xg(
            home_team_id, away_team_id, competition_id, season, match_date, features
        )

        # Get Poisson baseline predictions (if ensemble enabled)
        if use_ensemble:
            poisson_probs = self.poisson_model.predict_match_outcome(home_xg, away_xg)

        # RESULTADO (Match Winner)
        if self.models['result']:
            ml_probs = self.models['result'].predict_proba(X)[0]

            if use_ensemble:
                # ENSEMBLE: 70% ML + 30% Poisson
                w = self.ensemble_weights['result']
                home_win = w['ml'] * ml_probs[0] + w['poisson'] * poisson_probs['home_win']
                draw = w['ml'] * ml_probs[1] + w['poisson'] * poisson_probs['draw']
                away_win = w['ml'] * ml_probs[2] + w['poisson'] * poisson_probs['away_win']

                # Normalize to ensure sum = 1.0
                total = home_win + draw + away_win
                home_win /= total
                draw /= total
                away_win /= total

                predictions['result'] = {
                    'home_win': float(home_win),
                    'draw': float(draw),
                    'away_win': float(away_win),
                    'most_likely': ['H', 'D', 'A'][np.argmax([home_win, draw, away_win])],
                    'ml_home_win': float(ml_probs[0]),  # Include raw ML for comparison
                    'poisson_home_win': float(poisson_probs['home_win']),  # Include Poisson
                    'ensemble': True
                }
            else:
                # Pure ML (no ensemble)
                predictions['result'] = {
                    'home_win': float(ml_probs[0]),
                    'draw': float(ml_probs[1]),
                    'away_win': float(ml_probs[2]),
                    'most_likely': ['H', 'D', 'A'][np.argmax(ml_probs)],
                    'ensemble': False
                }

        # OVER 2.5
        if self.models['over_25']:
            ml_prob = self.models['over_25'].predict_proba(X)[0]

            if use_ensemble:
                # ENSEMBLE: 70% ML + 30% Poisson
                w = self.ensemble_weights['over_25']
                prob_over = w['ml'] * ml_prob[1] + w['poisson'] * poisson_probs['over_25']

                predictions['over_25'] = {
                    'no': float(1 - prob_over),
                    'yes': float(prob_over),
                    'ml_over': float(ml_prob[1]),
                    'poisson_over': float(poisson_probs['over_25']),
                    'ensemble': True
                }
            else:
                predictions['over_25'] = {
                    'no': float(ml_prob[0]),
                    'yes': float(ml_prob[1]),
                    'ensemble': False
                }

        # BTTS (Both Teams to Score)
        if self.models['btts']:
            ml_prob = self.models['btts'].predict_proba(X)[0]

            if use_ensemble:
                # ENSEMBLE: 40% ML + 60% Poisson (Poisson more reliable for BTTS)
                w = self.ensemble_weights['btts']
                prob_yes = w['ml'] * ml_prob[1] + w['poisson'] * poisson_probs['btts']

                predictions['btts'] = {
                    'no': float(1 - prob_yes),
                    'yes': float(prob_yes),
                    'ml_btts': float(ml_prob[1]),
                    'poisson_btts': float(poisson_probs['btts']),
                    'ensemble': True
                }
            else:
                predictions['btts'] = {
                    'no': float(ml_prob[0]),
                    'yes': float(ml_prob[1]),
                    'ensemble': False
                }

        # Add estimated xG to predictions
        predictions['xg'] = {
            'home_xg': float(home_xg),
            'away_xg': float(away_xg),
            'total_xg': float(home_xg + away_xg)
        }

        # CORNERS - Total predicho
        if self.models['total_corners']:
            predicted_total = self.models['total_corners'].predict(X)[0]
            predictions['total_corners'] = {
                'predicted': float(predicted_total),
                'avg': float(self.stats.get('avg_total_corners', 10.5))
            }

        # CORNERS - Over 9.5
        if self.models['over_95_corners']:
            prob = self.models['over_95_corners'].predict_proba(X)[0]
            predictions['over_95_corners'] = {
                'no': float(prob[0]),
                'yes': float(prob[1])
            }

        # CORNERS - Over 10.5
        if self.models['over_105_corners']:
            prob = self.models['over_105_corners'].predict_proba(X)[0]
            predictions['over_105_corners'] = {
                'no': float(prob[0]),
                'yes': float(prob[1])
            }

        # TIROS - Total predicho
        if self.models['total_shots']:
            predicted_total = self.models['total_shots'].predict(X)[0]
            predictions['total_shots'] = {
                'predicted': float(predicted_total),
                'avg': float(self.stats.get('avg_total_shots', 24.0))
            }

        # TIROS A PUERTA - Total predicho
        if self.models['total_shots_on_target']:
            predicted_total = self.models['total_shots_on_target'].predict(X)[0]
            predictions['total_shots_on_target'] = {
                'predicted': float(predicted_total),
                'avg': float(self.stats.get('avg_total_shots_on_target', 9.0))
            }

        # ASIAN HANDICAP (NEW in Phase 2)
        if self.models['goal_difference']:
            predicted_goal_diff = self.models['goal_difference'].predict(X)[0]

            # Convert to handicap probabilities
            handicap_probs = self.goal_diff_to_handicap_probs(predicted_goal_diff)

            predictions['handicap'] = {
                'predicted_goal_diff': float(predicted_goal_diff),
                'probabilities': handicap_probs,
                'recommended_lines': self._get_recommended_handicap_lines(predicted_goal_diff, handicap_probs)
            }

        return predictions

    def _get_recommended_handicap_lines(self, goal_diff: float, handicap_probs: Dict) -> List[str]:
        """
        Suggest which handicap lines to consider based on predicted goal difference.

        Args:
            goal_diff: Predicted goal difference
            handicap_probs: Handicap probabilities from goal_diff_to_handicap_probs

        Returns:
            List of recommended handicap lines to bet
        """
        recommendations = []

        # Strong home favorite (goal diff > 1.5)
        if goal_diff > 1.5:
            if handicap_probs['home_minus_15']['home'] > 0.6:
                recommendations.append('home_minus_15')  # Home -1.5
            else:
                recommendations.append('home_minus_05')  # Home -0.5 (safer)

        # Moderate home favorite (0.5 < goal diff <= 1.5)
        elif goal_diff > 0.5:
            recommendations.append('home_minus_05')  # Home -0.5

        # Close match (-0.5 < goal diff <= 0.5)
        elif abs(goal_diff) <= 0.5:
            recommendations.append('away_plus_05')  # Away +0.5 (safer)
            recommendations.append('home_minus_05')  # Consider both sides

        # Moderate away favorite (-1.5 < goal diff <= -0.5)
        elif goal_diff < -0.5:
            recommendations.append('away_plus_05')  # Away +0.5

        # Strong away favorite (goal diff < -1.5)
        else:
            if handicap_probs['away_plus_15']['away'] > 0.6:
                recommendations.append('away_plus_15')  # Away +1.5
            else:
                recommendations.append('away_plus_05')  # Away +0.5 (safer)

        return recommendations

    def save_models(self, path: str = 'enhanced_models.pkl'):
        """Guardar modelos"""
        data = {
            'models': self.models,
            'stats': self.stats,
            'feature_columns': self.ENHANCED_FEATURE_COLUMNS,
            'training_results': getattr(self, 'training_results', {})
        }

        with open(path, 'wb') as f:
            pickle.dump(data, f)

        print(f"\nModelos guardados en: {path}")

    def load_models(self, path: str = 'enhanced_models.pkl'):
        """Cargar modelos"""
        with open(path, 'rb') as f:
            data = pickle.load(f)

        self.models = data['models']
        self.stats = data['stats']
        self.ENHANCED_FEATURE_COLUMNS = data['feature_columns']
        self.training_results = data.get('training_results', {})

        print("Modelos mejorados cargados exitosamente!")

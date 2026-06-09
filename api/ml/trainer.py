"""
Walk-forward cross-validated LightGBM training (SQLite version).
One bundle per stat_type containing 4 models:
  q15  — quantile α=0.15 (floor)
  q50  — quantile α=0.50 (median)
  q85  — quantile α=0.85 (ceiling)
  tweedie — expected count + overdispersion phi

Champion/challenger: new bundle only replaces saved bundle if CV MAE improves.
AUC gate is no longer used — regression MAE is the quality gate.
"""
import os
import json
import logging
import math
import numpy as np
import pandas as pd
from datetime import datetime
from sklearn.model_selection import TimeSeriesSplit
from sklearn.metrics import mean_absolute_error
import lightgbm as lgb
import joblib

from db import get_conn
from ml.features import STAT_COL_MAP, FEATURE_COLUMNS, build_feature_row

ARTIFACTS_DIR = os.getenv("ARTIFACTS_DIR", os.path.join(os.path.dirname(__file__), "../../data/artifacts"))
os.makedirs(ARTIFACTS_DIR, exist_ok=True)

logger = logging.getLogger(__name__)

_LGBM_BASE = dict(
    n_estimators=400,
    learning_rate=0.05,
    max_depth=5,
    num_leaves=31,
    min_child_samples=15,
    subsample=0.8,
    colsample_bytree=0.8,
    random_state=42,
    n_jobs=1,
    verbose=-1,
)

# Overrides for small datasets (<500 rows): reduce tree complexity to prevent
# overfit on tiny CV folds (fold size ~33–80 rows with 5-split walk-forward).
_LGBM_SMALL_N = dict(
    n_estimators=150,
    learning_rate=0.05,
    max_depth=4,
    num_leaves=15,
    min_child_samples=10,
    subsample=0.8,
    colsample_bytree=0.8,
    reg_lambda=1.0,
    random_state=42,
    n_jobs=1,
    verbose=-1,
)

# Minimum prop-line rows before using prop-lines instead of game-logs.
# Raised to 5000: prop_lines counts (max ~643 as of June 2026) are too small
# to produce reliable walk-forward CV folds. Keep all stats on the 17k-row
# game-logs regime until multiple seasons of prop-line data have accumulated.
_PROPLINES_FALLBACK_THRESHOLD = 5000


def _make_bundle(X: pd.DataFrame, y: pd.Series, params: dict | None = None) -> dict:
    """Train q15/q50/q85/tweedie models and estimate phi.

    Pass params=_LGBM_SMALL_N for datasets with fewer than 500 rows to reduce
    tree complexity and prevent overfit on tiny walk-forward CV folds.
    """
    p = params if params is not None else _LGBM_BASE
    q15 = lgb.LGBMRegressor(objective="quantile", alpha=0.15, **p)
    q50 = lgb.LGBMRegressor(objective="quantile", alpha=0.50, **p)
    q85 = lgb.LGBMRegressor(objective="quantile", alpha=0.85, **p)
    tweedie = lgb.LGBMRegressor(
        objective="tweedie", tweedie_variance_power=1.5, **p
    )

    q15.fit(X, y)
    q50.fit(X, y)
    q85.fit(X, y)
    tweedie.fit(X, y)

    # Estimate overdispersion phi = Var(residuals) / mean(mu)
    mu_preds = tweedie.predict(X)
    residuals = np.array(y) - mu_preds
    phi = float(np.var(residuals) / max(float(np.mean(mu_preds)), 0.01))
    phi = max(phi, 1.0)  # phi < 1 is theoretically impossible for Tweedie

    return {
        "q15":     q15,
        "q50":     q50,
        "q85":     q85,
        "tweedie": tweedie,
        "phi":     phi,
        "features": FEATURE_COLUMNS,
    }


def _l5_proxy_line(conn, player_id: int, game_id: int, col: str) -> float | None:
    """L5 avg of col in games strictly before game_id — same proxy as backtest."""
    cur = conn.execute(f"""
        SELECT AVG(sub.val) AS l5
        FROM (
            SELECT pl.{col} AS val
            FROM player_logs pl
            JOIN games g ON g.id = pl.game_id
            WHERE pl.player_id = ?
              AND g.id < ?
              AND pl.exclude_blowout = 0
              AND pl.exclude_injury_out = 0
              AND pl.{col} IS NOT NULL
            ORDER BY g.game_time DESC
            LIMIT 5
        ) sub
    """, (player_id, game_id))
    row = cur.fetchone()
    val = row["l5"] if row else None
    return float(val) if val is not None else None


def build_training_data(stat_type: str) -> tuple[pd.DataFrame, bool]:
    col = STAT_COL_MAP[stat_type]
    rows = []
    proplines_count = 0

    with get_conn() as conn:
        cur = conn.cursor()

        # ── Primary: use real prop lines ─────────────────────────
        cur.execute("""
            SELECT pl.player_id, pl.game_id, pl.line_score,
                   pl.created_at AS line_date
            FROM prop_lines pl
            JOIN games g ON g.id = pl.game_id
            WHERE pl.stat_type = ? AND g.status = 'final'
            ORDER BY pl.created_at
        """, (stat_type,))
        lines = cur.fetchall()

        for line_row in lines:
            pid       = line_row["player_id"]
            gid       = line_row["game_id"]
            line      = float(line_row["line_score"])
            line_date = line_row["line_date"]

            cur.execute(f"""
                SELECT {col} AS actual FROM player_logs
                WHERE player_id = ? AND game_id = ?
                  AND exclude_blowout = 0 AND exclude_injury_out = 0
            """, (pid, gid))
            actual_row = cur.fetchone()
            if not actual_row or actual_row["actual"] is None:
                continue

            try:
                feat = build_feature_row(pid, gid, stat_type, line)
            except Exception:
                continue

            feat["target"] = float(actual_row["actual"])
            feat["date"]   = line_date
            rows.append(feat)

        # ── Fallback: build from game logs when prop_lines insufficient ──
        # Threshold is 500: all 2026-only stats (95–412 rows) fall back to the
        # 17k-row game-logs regime, which gives walk-forward CV folds large
        # enough to produce reliable MAE estimates and beat prior champions.
        proplines_count = len(rows)
        if proplines_count < _PROPLINES_FALLBACK_THRESHOLD:
            logger.info(f"{stat_type}: only {len(rows)} prop-line rows — building from game logs")
            cur.execute("""
                SELECT DISTINCT pl.player_id, pl.game_id, g.game_time
                FROM player_logs pl
                JOIN games g ON g.id = pl.game_id
                WHERE g.status = 'final'
                  AND pl.exclude_injury_out = 0
                ORDER BY g.game_time
            """)
            combos = cur.fetchall()

            for combo in combos:
                pid = combo["player_id"]
                gid = combo["game_id"]

                cur.execute(f"""
                    SELECT {col} AS actual FROM player_logs
                    WHERE player_id = ? AND game_id = ?
                      AND exclude_blowout = 0
                """, (pid, gid))
                actual_row = cur.fetchone()
                if not actual_row or actual_row["actual"] is None:
                    continue

                proxy_line = _l5_proxy_line(conn, pid, gid, col)
                if proxy_line is None:
                    continue

                try:
                    feat = build_feature_row(pid, gid, stat_type, proxy_line)
                except Exception:
                    continue

                feat["target"] = float(actual_row["actual"])
                feat["date"]   = combo["game_time"]
                rows.append(feat)

    if not rows:
        return pd.DataFrame(), False

    used_proplines = proplines_count >= _PROPLINES_FALLBACK_THRESHOLD
    return pd.DataFrame(rows).sort_values("date").reset_index(drop=True), used_proplines


def train_model(stat_type: str) -> dict:
    logger.info(f"Training bundle for {stat_type}...")
    df, used_proplines = build_training_data(stat_type)

    if len(df) < 30:
        logger.warning(f"Not enough training data for {stat_type}: {len(df)} rows")
        return {"stat_type": stat_type, "status": "skipped", "rows": len(df)}

    X = df[FEATURE_COLUMNS].fillna(0)
    y = df["target"]

    # Select LightGBM hyperparameters based on dataset size.
    # Small datasets produce fold sizes of ~33–80 rows with 5-split walk-forward
    # CV; _LGBM_SMALL_N reduces tree complexity to prevent overfit on those folds.
    lgbm_params = _LGBM_SMALL_N if len(df) < 500 else _LGBM_BASE
    logger.info(f"{stat_type}: {len(df)} rows → using {'small-N' if len(df) < 500 else 'standard'} LightGBM params")

    # ── Walk-forward CV — evaluate q50 MAE + collect conformal scores ──
    tscv = TimeSeriesSplit(n_splits=5)
    mae_scores = []
    cal_scores = []
    for train_idx, test_idx in tscv.split(X):
        X_tr, X_te = X.iloc[train_idx], X.iloc[test_idx]
        y_tr, y_te = y.iloc[train_idx], y.iloc[test_idx]
        if len(y_te) < 5:
            continue
        cv_bundle = _make_bundle(X_tr, y_tr, params=lgbm_params)
        preds_q50 = cv_bundle["q50"].predict(X_te)
        preds_q15 = cv_bundle["q15"].predict(X_te)
        preds_q85 = cv_bundle["q85"].predict(X_te)
        mae_scores.append(mean_absolute_error(y_te, preds_q50))
        y_arr = np.array(y_te)
        cal_scores.extend(np.maximum(preds_q15 - y_arr, y_arr - preds_q85).tolist())

    mean_mae = float(np.mean(mae_scores)) if mae_scores else 999.0
    logger.info(f"{stat_type} CV MAE: {mean_mae:.4f}")

    # Conformal threshold η: smallest expansion of [q15, q85] achieving ≥70%
    # empirical coverage on CV holdouts. Clipped to ≥0 — never deflates the interval.
    if cal_scores:
        n_cal   = len(cal_scores)
        q_level = min(np.ceil((n_cal + 1) * 0.70) / n_cal, 1.0)
        conformal_threshold = max(float(np.quantile(cal_scores, q_level)), 0.0)
        logger.info(f"{stat_type} conformal η={conformal_threshold:.4f} (n_cal={n_cal})")
    else:
        conformal_threshold = None
        n_cal = 0

    existing_meta           = get_model_meta(stat_type)
    champion_mae            = existing_meta.get("cv_mae") if existing_meta else None
    champion_with_proplines = existing_meta.get("trained_with_proplines", False) if existing_meta else False

    # ── Champion/challenger deployment decision ───────────────────
    regime_match = used_proplines == champion_with_proplines
    if champion_mae is None:
        deployed = True
        deploy_reason = "no prior champion — deploying as initial baseline"
    elif not regime_match:
        deployed = True
        champion_regime   = "prop-lines" if champion_with_proplines else "game-logs"
        challenger_regime = "prop-lines" if used_proplines else "game-logs"
        deploy_reason = (
            f"regime mismatch (champion={champion_regime}, challenger={challenger_regime})"
            " — deploying as new baseline"
        )
    elif mean_mae < float(champion_mae):
        deployed = True
        deploy_reason = f"MAE improved {float(champion_mae):.4f} → {mean_mae:.4f} — deploying"
    else:
        deployed = False
        deploy_reason = f"MAE regressed {float(champion_mae):.4f} → {mean_mae:.4f} — keeping champion"

    logger.info(f"{stat_type}: {deploy_reason}")

    bundle_path = os.path.join(ARTIFACTS_DIR, f"model_{stat_type}_bundle.joblib")
    meta_path   = os.path.join(ARTIFACTS_DIR, f"model_{stat_type}_meta.json")

    if deployed:
        # ── Train final bundle on full dataset ───────────────────
        final_bundle = _make_bundle(X, y, params=lgbm_params)
        joblib.dump(final_bundle, bundle_path)

        meta = {
            "stat_type":              stat_type,
            "trained_at":             datetime.utcnow().isoformat(),
            "cv_mae":                 round(mean_mae, 4),
            "rows":                   len(df),
            "phi":                    round(final_bundle["phi"], 4),
            "version":                datetime.utcnow().strftime("%Y%m%d_%H%M"),
            "feature_columns":        FEATURE_COLUMNS,
            "status":                 "champion",
            "trained_with_proplines": used_proplines,
        }
        with open(meta_path, "w") as f:
            json.dump(meta, f)

    # Calibrator saved unconditionally — safe because regime mismatch always deploys,
    # so the calibrator always matches the deployed bundle's training regime.
    if conformal_threshold is not None:
        cal_path = os.path.join(ARTIFACTS_DIR, f"model_{stat_type}_calibrator.json")
        with open(cal_path, "w") as f:
            json.dump({
                "stat_type": stat_type,
                "threshold": round(conformal_threshold, 4),
                "n_cal":     n_cal,
                "alpha":     0.30,
                "fitted_at": datetime.utcnow().isoformat(),
            }, f)

    now = datetime.utcnow().isoformat()
    with get_conn() as conn:
        if deployed:
            conn.execute("""
                INSERT INTO system_status (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """, (f"model_{stat_type}_mae", str(round(mean_mae, 4)), now))
        conn.execute("""
            INSERT INTO system_status (key, value, updated_at)
            VALUES ('last_model_retrain', ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, (now, now))

    return {
        "stat_type":              stat_type,
        "cv_mae":                 round(mean_mae, 4),
        "champion_mae":           round(float(champion_mae), 4) if champion_mae is not None else None,
        "rows":                   len(df),
        "deployed":               deployed,
        "trained_with_proplines": used_proplines,
        "deploy_reason":          deploy_reason,
    }


def _suppression_rates_7d(conn) -> dict:
    cur = conn.execute("""
        SELECT stat_type,
               SUM(CASE WHEN src = 'suppressed' THEN cnt ELSE 0 END) AS sup_cnt,
               SUM(cnt) AS total_cnt
        FROM (
            SELECT stat_type, 'suppressed' AS src, COUNT(*) AS cnt
            FROM suppressed_picks
            WHERE created_at >= datetime('now', '-7 days')
            GROUP BY stat_type
            UNION ALL
            SELECT stat_type, 'published' AS src, COUNT(*) AS cnt
            FROM predictions
            WHERE created_at >= datetime('now', '-7 days')
            GROUP BY stat_type
        )
        GROUP BY stat_type
    """)
    return {
        row["stat_type"]: round(row["sup_cnt"] / row["total_cnt"], 4)
        for row in cur.fetchall()
        if row["total_cnt"]
    }


def train_all() -> dict:
    import gc
    results = {}
    for stat in STAT_COL_MAP:
        try:
            results[stat] = train_model(stat)
        except Exception as e:
            logger.error(f"Training failed for {stat}: {e}")
            results[stat] = {"status": "error", "error": str(e)}
        gc.collect()  # free model memory before next stat

    with get_conn() as conn:
        suppression_rates = _suppression_rates_7d(conn)

    summary = {
        stat: {**result, "suppression_rate_7d": suppression_rates.get(stat)}
        for stat, result in results.items()
    }
    logger.info("TRAINING_SUMMARY %s", json.dumps({
        "run_at": datetime.utcnow().isoformat(),
        "stats":  summary,
    }))

    # ── Canary: same-regime deployment with MAE regression ───────
    # Should never fire after the step-2 gate fix. Any hit means the
    # deployment gate has a bug and the wrong model is now in production.
    for stat, result in results.items():
        if (
            result.get("deployed")
            and result.get("champion_mae") is not None
            and result.get("cv_mae", 0) > result.get("champion_mae", float("inf"))
            and "regime mismatch" not in result.get("deploy_reason", "")
        ):
            logger.error(
                "CANARY deployed=true but MAE regressed: stat=%s cv_mae=%s champion_mae=%s deploy_reason=%s",
                stat, result.get("cv_mae"), result.get("champion_mae"), result.get("deploy_reason"),
            )

    return results


def load_model(stat_type: str):
    """
    Returns the LightGBM bundle dict (new) or legacy sklearn Pipeline.
    Returns None if no artifact exists.
    """
    # Prefer new bundle
    bundle_path = os.path.join(ARTIFACTS_DIR, f"model_{stat_type}_bundle.joblib")
    if os.path.exists(bundle_path):
        return joblib.load(bundle_path)

    # Fall back to old GBC artifact
    legacy_path = os.path.join(ARTIFACTS_DIR, f"model_{stat_type}.joblib")
    if os.path.exists(legacy_path):
        return joblib.load(legacy_path)

    return None


def get_model_meta(stat_type: str) -> dict:
    path = os.path.join(ARTIFACTS_DIR, f"model_{stat_type}_meta.json")
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f)


def load_calibrator(stat_type: str) -> dict | None:
    path = os.path.join(ARTIFACTS_DIR, f"model_{stat_type}_calibrator.json")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)

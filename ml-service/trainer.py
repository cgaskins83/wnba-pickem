"""
Walk-forward cross-validated GradientBoostingClassifier training.
One model per stat_type. Target: will player go OVER the line?
"""
import os
import json
import logging
import numpy as np
import pandas as pd
from datetime import datetime
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.model_selection import TimeSeriesSplit
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline
import joblib

from db import get_conn
from features import STAT_COL_MAP, FEATURE_COLUMNS

ARTIFACTS_DIR = os.getenv("ARTIFACTS_DIR", "/app/artifacts")
AUC_THRESHOLD = 0.60
os.makedirs(ARTIFACTS_DIR, exist_ok=True)

logger = logging.getLogger(__name__)


def build_training_data(stat_type: str) -> pd.DataFrame:
    col = STAT_COL_MAP[stat_type]
    rows = []

    with get_conn() as conn:
        cur = conn.cursor()
        # Pull all prop lines with a known outcome
        cur.execute("""
            SELECT pl.player_id, pl.game_id, pl.line_score,
                   pl.created_at AS line_date
            FROM prop_lines pl
            JOIN games g ON g.id = pl.game_id
            WHERE pl.stat_type = %s AND g.status = 'final'
            ORDER BY pl.created_at
        """, (stat_type,))
        lines = cur.fetchall()

        for line_row in lines:
            pid, gid, line, line_date = (
                line_row["player_id"], line_row["game_id"],
                float(line_row["line_score"]), line_row["line_date"]
            )
            # Actual outcome
            cur.execute(f"""
                SELECT {col} FROM player_logs
                WHERE player_id = %s AND game_id = %s
                  AND exclude_blowout = FALSE
                  AND exclude_injury_out = FALSE
            """, (pid, gid))
            actual = cur.fetchone()
            if not actual or actual[col] is None:
                continue

            y = 1 if float(actual[col]) >= line else 0

            try:
                from features import build_feature_row
                feat = build_feature_row(pid, gid, stat_type, line)
            except Exception:
                continue

            feat["target"] = y
            feat["date"] = line_date
            rows.append(feat)

    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows).sort_values("date").reset_index(drop=True)
    return df


def train_model(stat_type: str) -> dict:
    logger.info(f"Training model for {stat_type}...")
    df = build_training_data(stat_type)

    if len(df) < 30:
        logger.warning(f"Not enough training data for {stat_type}: {len(df)} rows")
        return {"stat_type": stat_type, "status": "skipped", "rows": len(df)}

    X = df[FEATURE_COLUMNS].fillna(0)
    y = df["target"]

    # Walk-forward CV
    tscv = TimeSeriesSplit(n_splits=5)
    auc_scores = []
    for train_idx, test_idx in tscv.split(X):
        X_tr, X_te = X.iloc[train_idx], X.iloc[test_idx]
        y_tr, y_te = y.iloc[train_idx], y.iloc[test_idx]
        if len(y_te.unique()) < 2:
            continue
        clf = Pipeline([
            ("scaler", StandardScaler()),
            ("gbc", GradientBoostingClassifier(
                n_estimators=200, max_depth=4,
                learning_rate=0.05, subsample=0.8,
                random_state=42
            ))
        ])
        clf.fit(X_tr, y_tr)
        proba = clf.predict_proba(X_te)[:, 1]
        auc_scores.append(roc_auc_score(y_te, proba))

    mean_auc = float(np.mean(auc_scores)) if auc_scores else 0.0
    logger.info(f"{stat_type} CV AUC: {mean_auc:.4f}")

    # Full retrain on all data
    final_model = Pipeline([
        ("scaler", StandardScaler()),
        ("gbc", GradientBoostingClassifier(
            n_estimators=300, max_depth=4,
            learning_rate=0.05, subsample=0.8,
            random_state=42
        ))
    ])
    final_model.fit(X.fillna(0), y)

    artifact_path = os.path.join(ARTIFACTS_DIR, f"model_{stat_type}.joblib")
    meta_path = os.path.join(ARTIFACTS_DIR, f"model_{stat_type}_meta.json")

    joblib.dump(final_model, artifact_path)
    meta = {
        "stat_type": stat_type,
        "trained_at": datetime.utcnow().isoformat(),
        "cv_auc": round(mean_auc, 4),
        "rows": len(df),
        "meets_threshold": mean_auc >= AUC_THRESHOLD,
        "version": datetime.utcnow().strftime("%Y%m%d_%H%M"),
        "feature_columns": FEATURE_COLUMNS,
    }
    with open(meta_path, "w") as f:
        json.dump(meta, f)

    # Update system_status
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO system_status (key, value, updated_at) VALUES (%s, %s, NOW())
            ON CONFLICT (key) DO UPDATE SET value = %s, updated_at = NOW()
        """, (f"model_{stat_type}_auc", str(round(mean_auc, 4)), str(round(mean_auc, 4))))
        cur.execute("""
            INSERT INTO system_status (key, value, updated_at) VALUES (%s, %s, NOW())
            ON CONFLICT (key) DO UPDATE SET value = %s, updated_at = NOW()
        """, ("last_model_retrain", datetime.utcnow().isoformat(), datetime.utcnow().isoformat()))

    return meta


def train_all():
    results = {}
    for stat in STAT_COL_MAP:
        try:
            results[stat] = train_model(stat)
        except Exception as e:
            logger.error(f"Training failed for {stat}: {e}")
            results[stat] = {"status": "error", "error": str(e)}
    return results


def load_model(stat_type: str):
    path = os.path.join(ARTIFACTS_DIR, f"model_{stat_type}.joblib")
    if not os.path.exists(path):
        return None
    return joblib.load(path)


def get_model_meta(stat_type: str) -> dict:
    path = os.path.join(ARTIFACTS_DIR, f"model_{stat_type}_meta.json")
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f)

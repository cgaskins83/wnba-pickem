"""
Walk-forward cross-validated GradientBoostingClassifier training (SQLite version).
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
from ml.features import STAT_COL_MAP, FEATURE_COLUMNS, build_feature_row

ARTIFACTS_DIR = os.getenv("ARTIFACTS_DIR", os.path.join(os.path.dirname(__file__), "../../data/artifacts"))
AUC_THRESHOLD = 0.60
os.makedirs(ARTIFACTS_DIR, exist_ok=True)

logger = logging.getLogger(__name__)


def build_training_data(stat_type: str) -> pd.DataFrame:
    col = STAT_COL_MAP[stat_type]
    rows = []

    with get_conn() as conn:
        cur = conn.cursor()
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
            pid      = line_row["player_id"]
            gid      = line_row["game_id"]
            line     = float(line_row["line_score"])
            line_date = line_row["line_date"]

            cur.execute(f"""
                SELECT {col} AS actual FROM player_logs
                WHERE player_id = ? AND game_id = ?
                  AND exclude_blowout = 0
                  AND exclude_injury_out = 0
            """, (pid, gid))
            actual_row = cur.fetchone()
            if not actual_row or actual_row["actual"] is None:
                continue

            y = 1 if float(actual_row["actual"]) >= line else 0

            try:
                feat = build_feature_row(pid, gid, stat_type, line)
            except Exception:
                continue

            feat["target"] = y
            feat["date"]   = line_date
            rows.append(feat)

    if not rows:
        return pd.DataFrame()

    return pd.DataFrame(rows).sort_values("date").reset_index(drop=True)


def train_model(stat_type: str) -> dict:
    logger.info(f"Training model for {stat_type}...")
    df = build_training_data(stat_type)

    if len(df) < 30:
        logger.warning(f"Not enough training data for {stat_type}: {len(df)} rows")
        return {"stat_type": stat_type, "status": "skipped", "rows": len(df)}

    X = df[FEATURE_COLUMNS].fillna(0)
    y = df["target"]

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
                random_state=42,
            ))
        ])
        clf.fit(X_tr, y_tr)
        proba = clf.predict_proba(X_te)[:, 1]
        auc_scores.append(roc_auc_score(y_te, proba))

    mean_auc = float(np.mean(auc_scores)) if auc_scores else 0.0
    logger.info(f"{stat_type} CV AUC: {mean_auc:.4f}")

    final_model = Pipeline([
        ("scaler", StandardScaler()),
        ("gbc", GradientBoostingClassifier(
            n_estimators=300, max_depth=4,
            learning_rate=0.05, subsample=0.8,
            random_state=42,
        ))
    ])
    final_model.fit(X.fillna(0), y)

    artifact_path = os.path.join(ARTIFACTS_DIR, f"model_{stat_type}.joblib")
    meta_path     = os.path.join(ARTIFACTS_DIR, f"model_{stat_type}_meta.json")

    joblib.dump(final_model, artifact_path)
    meta = {
        "stat_type":       stat_type,
        "trained_at":      datetime.utcnow().isoformat(),
        "cv_auc":          round(mean_auc, 4),
        "rows":            len(df),
        "meets_threshold": mean_auc >= AUC_THRESHOLD,
        "version":         datetime.utcnow().strftime("%Y%m%d_%H%M"),
        "feature_columns": FEATURE_COLUMNS,
    }
    with open(meta_path, "w") as f:
        json.dump(meta, f)

    now = datetime.utcnow().isoformat()
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO system_status (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, (f"model_{stat_type}_auc", str(round(mean_auc, 4)), now))
        conn.execute("""
            INSERT INTO system_status (key, value, updated_at)
            VALUES ('last_model_retrain', ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, (now, now))

    return meta


def train_all() -> dict:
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

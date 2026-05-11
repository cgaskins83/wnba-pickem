"""
Run predictions for a single player/game/stat/line or a full slate (SQLite version).

New bundles (LightGBM): use Tweedie mu + phi → Normal approx p_over/p_under.
Legacy bundles (GBC sklearn Pipeline): fall back to binary classify probability.
"""
import json
import math
import logging
import pandas as pd
from datetime import datetime

from db import get_conn
from ml.features import build_feature_row, FEATURE_COLUMNS, STAT_COL_MAP
from ml.trainer import load_model, get_model_meta
from ml.prob_utils import p_over, p_under

logger = logging.getLogger(__name__)

OVER_ODDS  = -115
UNDER_ODDS = -115


def american_to_decimal(odds: int) -> float:
    return (odds / 100 + 1) if odds > 0 else (100 / abs(odds) + 1)


def kelly(prob: float, odds: int, fraction: float = 1.0) -> float:
    b = american_to_decimal(odds) - 1
    q = 1 - prob
    k = (b * prob - q) / b
    return max(0.0, round(k * fraction, 4))


def _is_lgbm_bundle(model) -> bool:
    """True if model is our new LightGBM dict bundle."""
    return isinstance(model, dict) and "tweedie" in model


def _get_shrinkage(player_id: int, game_id: int, stat_type: str, k: int = 5) -> tuple:
    """
    Bayesian shrinkage: weight = n / (n + k).
    Returns (weight, n_season_games, prior_avg).

    Cases:
      n=0, prior exists  → weight=0.0, use 100% career baseline (injury return)
      n=0, no prior      → weight=0.0, prior_avg=None (rookie — caller suppresses pick)
      n≥1, prior exists  → blend model and baseline smoothly
      game_id=None       → weight=1.0, skip shrinkage
    """
    col = STAT_COL_MAP.get(stat_type.upper())
    if not col:
        return 1.0, 99, None

    with get_conn() as conn:
        current_season = None
        if game_id:
            row = conn.execute("SELECT season FROM games WHERE id = ?", (game_id,)).fetchone()
            current_season = row["season"] if row else None
        if not current_season:
            return 1.0, 99, None

        # Per-player current-season game count (excludes the game being predicted)
        n_row = conn.execute(f"""
            SELECT COUNT(*) AS n FROM player_logs pl
            JOIN games g ON g.id = pl.game_id
            WHERE pl.player_id = ?
              AND g.season = ?
              AND (? = 0 OR g.id != ?)
              AND pl.{col} IS NOT NULL
              AND pl.exclude_blowout = 0
              AND pl.exclude_injury_out = 0
        """, (player_id, current_season, game_id or 0, game_id or 0)).fetchone()
        n = n_row["n"] if n_row else 0

        weight = n / (n + k)

        # No shrinkage needed once weight is high enough
        if weight >= 0.9:
            return weight, n, None

        # Prior career average — last 30 games before current season
        prior_row = conn.execute(f"""
            SELECT AVG(val) AS avg_val FROM (
                SELECT pl.{col} AS val
                FROM player_logs pl
                JOIN games g ON g.id = pl.game_id
                WHERE pl.player_id = ?
                  AND g.season < ?
                  AND pl.{col} IS NOT NULL
                  AND pl.exclude_blowout = 0
                  AND pl.exclude_injury_out = 0
                ORDER BY g.game_time DESC
                LIMIT 30
            )
        """, (player_id, current_season)).fetchone()
        prior_avg = float(prior_row["avg_val"]) if prior_row and prior_row["avg_val"] else None

    return weight, n, prior_avg


def predict_single(player_id: int, game_id: int, stat_type: str, line: float,
                   prop_line_id: int = None, store: bool = True) -> dict:
    model = load_model(stat_type)
    if model is None:
        raise ValueError(f"No trained model for {stat_type}. Run /train-sync first.")

    meta = get_model_meta(stat_type)

    try:
        feat = build_feature_row(player_id, game_id, stat_type, line)
    except Exception as e:
        raise ValueError(f"Feature build failed: {e}")

    X = pd.DataFrame([feat])[FEATURE_COLUMNS].fillna(0)

    # ── Early-season shrinkage ────────────────────────────────────
    # weight = n / (n + k): 0.0 at n=0, ~0.67 at n=10, ~0.91 at n=45
    shrink_weight, n_season_games, prior_avg = _get_shrinkage(player_id, game_id, stat_type)
    # Rookie/new signing with n=0 and no career history — suppress pick
    baseline_only = (shrink_weight == 0.0 and prior_avg is None)

    if _is_lgbm_bundle(model):
        # ── LightGBM quantile + Tweedie path ─────────────────────
        floor_pred   = float(model["q15"].predict(X)[0])
        median_pred  = float(model["q50"].predict(X)[0])
        ceiling_pred = float(model["q85"].predict(X)[0])
        mu           = float(model["tweedie"].predict(X)[0])
        mu           = max(mu, 0.01)
        phi          = float(model.get("phi", meta.get("phi", 2.5)))

        # Blend toward prior career baseline when current-season sample is thin
        if prior_avg is not None and shrink_weight < 1.0:
            mu          = shrink_weight * mu + (1 - shrink_weight) * prior_avg
            median_pred = shrink_weight * median_pred + (1 - shrink_weight) * prior_avg
            mu          = max(mu, 0.01)

        sigma        = math.sqrt(max(phi * mu, 0.01))

        prob_over_val  = p_over(mu, line, sigma)
        prob_under_val = p_under(mu, line, sigma)
    else:
        # ── Legacy GBC path ──────────────────────────────────────
        prob_over_val  = float(model.predict_proba(X)[0][1])
        prob_under_val = 1 - prob_over_val
        floor_pred = median_pred = ceiling_pred = mu = sigma = None

    direction  = "OVER" if prob_over_val >= prob_under_val else "UNDER"
    eff_prob   = prob_over_val if direction == "OVER" else prob_under_val
    edge_pct   = round((eff_prob - 0.5) * 100, 2)

    # Suppress picks with no career history — model prediction is untrustworthy
    if baseline_only:
        tier = "NONE"
    elif edge_pct >= 9:
        tier = "A"
    elif edge_pct >= 5:
        tier = "B"
    elif edge_pct >= 3:
        tier = "C"
    else:
        tier = "NONE"

    k_full    = kelly(eff_prob, OVER_ODDS, 1.0)
    k_half    = kelly(eff_prob, OVER_ODDS, 0.5)
    k_quarter = kelly(eff_prob, OVER_ODDS, 0.25)
    ev        = round(eff_prob * 1.0 - (1 - eff_prob) * 1.0, 4)

    result = {
        "player_id":       player_id,
        "game_id":         game_id,
        "stat_type":       stat_type,
        "line_score":      line,
        "model_prob":      round(prob_over_val, 4),
        "prob_under":      round(prob_under_val, 4),
        "floor_pred":      round(floor_pred,    2) if floor_pred   is not None else None,
        "median_pred":     round(median_pred,   2) if median_pred  is not None else None,
        "ceiling_pred":    round(ceiling_pred,  2) if ceiling_pred is not None else None,
        "mu":              round(mu,    3)          if mu    is not None else None,
        "sigma":           round(sigma, 3)          if sigma is not None else None,
        "edge_pct":        edge_pct,
        "confidence_tier": tier,
        "model_direction": direction,
        "kelly_full":      k_full,
        "kelly_half":      k_half,
        "kelly_quarter":   k_quarter,
        "ev_per_unit":     ev,
        "model_version":   meta.get("version", "unknown"),
        "feature_json":    feat,
        "prop_line_id":    prop_line_id,
        "n_season_games":  n_season_games,
        "shrink_weight":   round(shrink_weight, 3),
        "baseline_only":   baseline_only,
    }

    if store:
        with get_conn() as conn:
            cur = conn.execute("""
                INSERT OR IGNORE INTO predictions
                  (player_id, game_id, prop_line_id, stat_type, line_score,
                   model_prob, edge_pct, confidence_tier, model_direction,
                   kelly_full, kelly_half, kelly_quarter, ev_per_unit,
                   model_version, feature_json,
                   floor_pred, median_pred, ceiling_pred, mu, sigma)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                player_id, game_id, prop_line_id, stat_type, line,
                result["model_prob"], edge_pct, tier, direction,
                k_full, k_half, k_quarter, ev,
                result["model_version"], json.dumps(feat),
                result["floor_pred"], result["median_pred"],
                result["ceiling_pred"], result["mu"], result["sigma"],
            ))
            result["id"] = cur.lastrowid

    return result


def run_slate_predictions() -> list:
    """Run predictions for all standard PrizePicks lines on today's games."""
    results = []
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT pl.id, pl.player_id, g.id AS game_id, pl.stat_type, pl.line_score
            FROM prizepicks_lines pl
            JOIN players p ON p.id = pl.player_id
            JOIN games g ON g.home_team_id = p.team_id OR g.away_team_id = p.team_id
            WHERE date(g.game_time) = date('now')
              AND g.status IN ('scheduled', 'in_progress')
              AND COALESCE(pl.odds_type, 'standard') = 'standard'
              AND date(pl.fetched_at) = date('now')
        """)
        lines = cur.fetchall()

    for line_row in lines:
        try:
            pred = predict_single(
                player_id    = line_row["player_id"],
                game_id      = line_row["game_id"],
                stat_type    = line_row["stat_type"],
                line         = float(line_row["line_score"]),
                prop_line_id = None,
            )
            results.append(pred)
        except Exception as e:
            logger.warning(f"Prediction skipped for line {line_row['id']}: {e}")

    # Refresh PP edges so the Live Board reflects new predictions immediately
    try:
        _refresh_pp_edges()
    except Exception as e:
        logger.warning(f"Edge recompute after slate failed: {e}")

    return results


def _refresh_pp_edges():
    """Recompute prizepicks_edges from today's stored PP lines using latest predictions."""
    from etl.prizepicks_client import compute_edges

    with get_conn() as conn:
        cur = conn.cursor()
        # Fetch today's lines in the same format compute_edges expects
        cur.execute("""
            SELECT pl.id AS line_id, pl.player_id, pl.stat_type,
                   pl.line_score AS line, pl.game_time,
                   COALESCE(pl.odds_type, 'standard') AS odds_type
            FROM prizepicks_lines pl
            WHERE date(pl.fetched_at) = date('now')
        """)
        rows = cur.fetchall()
        stored = [dict(r) for r in rows]

        # Clear stale edges for today before recomputing
        conn.execute("""
            DELETE FROM prizepicks_edges
            WHERE date(game_time) = date('now')
        """)

    if stored:
        compute_edges(stored)
        logger.info(f"Refreshed PP edges for {len(stored)} lines")

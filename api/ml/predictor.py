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
from ml.trainer import load_model, get_model_meta, load_calibrator
from ml.prob_utils import p_over, p_under

logger = logging.getLogger(__name__)

OVER_ODDS  = -115
UNDER_ODDS = -115

# Minimum gap (|mu - line|) below which a pick is suppressed as below-noise-floor.
# Set at ~25% of each stat's MAE — at this distance the signal is indistinguishable
# from model noise. Keyed by stat_type.
MIN_GAP = {
    "PTS": 2.0, "REB": 0.75, "AST": 0.5,
    "STL": 0.35,"BLK": 0.35, "3PM": 0.35,
    "PRA": 2.5, "PR":  2.0,  "PA":  1.75,
}

# Stats with no model edge in either direction (live: STL hits 35-37% on 96 picks).
SUPPRESSED_STAT_TYPES = {"STL"}

# Stat/direction combos where the market systematically underprices the line
# (live: PA UNDER hits 40% on 20 picks; PA OVER is fine at 59%).
SUPPRESSED_STAT_DIRECTIONS = {("PA", "UNDER")}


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


def cap_probability(p_over: float, floor: float = 0.15, ceiling: float = 0.85) -> float:
    return max(floor, min(ceiling, p_over))


def _get_shrinkage(player_id: int, game_id: int, stat_type: str, k: int = 2) -> tuple:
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


def _log_suppressed(player_id, game_id, stat_type, line, reason,
                    mu_raw, median_raw, mu_blended, median_blended,
                    n_season_games, shrink_weight, prob_over, direction):
    try:
        with get_conn() as conn:
            conn.execute("""
                INSERT INTO suppressed_picks
                  (player_id, game_id, stat_type, line_score, suppression_reason,
                   mu_raw, median_raw, mu_blended, median_blended,
                   n_season_games, shrink_weight, prob_over, model_direction)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (player_id, game_id, stat_type, line, reason,
                  mu_raw, median_raw, mu_blended, median_blended,
                  n_season_games, shrink_weight, prob_over, direction))
    except Exception as e:
        logger.warning(f"suppressed_picks log failed ({reason}): {e}")


def predict_single(player_id: int, game_id: int, stat_type: str, line: float,
                   prop_line_id: int = None, store: bool = True) -> dict:
    model = load_model(stat_type)
    if model is None:
        raise ValueError(f"No trained model for {stat_type}. Run /train-sync first.")

    meta       = get_model_meta(stat_type)
    calibrator = load_calibrator(stat_type)

    try:
        feat = build_feature_row(player_id, game_id, stat_type, line)
    except Exception as e:
        raise ValueError(f"Feature build failed: {e}")

    X = pd.DataFrame([feat])[FEATURE_COLUMNS].fillna(0)

    # ── Step 1: Raw model output (pre-shrinkage) ──────────────────
    if _is_lgbm_bundle(model):
        floor_pred   = float(model["q15"].predict(X)[0])
        median_raw   = float(model["q50"].predict(X)[0])
        ceiling_pred = float(model["q85"].predict(X)[0])
        mu_raw       = max(float(model["tweedie"].predict(X)[0]), 0.01)
        phi          = float(model.get("phi", meta.get("phi", 2.5)))
    else:
        floor_pred = median_raw = ceiling_pred = mu_raw = phi = None

    # ── Step 2: Bayesian shrinkage — blend toward career baseline ──
    # weight = n / (n + k): 0.0 at n=0 → pure baseline; ~0.9 at n=45 → mostly model
    shrink_weight, n_season_games, prior_avg = _get_shrinkage(player_id, game_id, stat_type)

    if _is_lgbm_bundle(model):
        # ── Use q50 (median) as primary mu ───────────────────────────────────
        # Tweedie variance_power=1.5 asymmetrically penalizes over-predictions,
        # causing systematic ~20% downward bias in its mean (mu_raw). q50 uses
        # symmetric quantile loss and is better calibrated as a location estimate.
        # mu_raw is retained only for phi-based sigma when no calibrator exists.
        if prior_avg is not None and shrink_weight < 1.0:
            mu_blended     = max(shrink_weight * median_raw + (1 - shrink_weight) * prior_avg, 0.01)
            median_blended = median_raw  # keep q50 pure — don't blend with prior
        else:
            mu_blended     = max(median_raw, 0.01)
            median_blended = median_raw

        # Light L5 form adjustment — q50 may still under-weight very recent form.
        # Reduced to 0.15 (was 0.35 against Tweedie); only applied upward.
        _l5 = float(feat.get("l5_avg", mu_blended))
        _W  = 0.15
        if _l5 > mu_blended:
            mu_blended     = max(_W * _l5 + (1 - _W) * mu_blended, 0.01)
            median_blended = _W * _l5 + (1 - _W) * median_blended

        if calibrator is not None:
            eta     = float(calibrator["threshold"])
            q15_cal = max(floor_pred - eta, 0.0)
            q85_cal = ceiling_pred + eta
            sigma   = max((q85_cal - q15_cal) / (2 * 1.0364), 0.01)
        else:
            sigma = math.sqrt(max(phi * mu_blended, 0.01))
        # Use pure q50 (median_blended) for p_over — better calibrated than
        # shrunk mu_blended. mu_blended retained for logging and sigma only.
        prob_over_val  = p_over(median_blended, line, sigma)
        prob_under_val = p_under(median_blended, line, sigma)
        mu             = mu_blended    # conservative shrunk estimate — logged only
        median_pred    = median_blended
    else:
        # Legacy GBC — no shrinkage path
        prob_over_val  = float(model.predict_proba(X)[0][1])
        prob_under_val = 1 - prob_over_val
        mu_blended = median_blended = mu = median_pred = sigma = None
        mu_raw = median_raw = None

    # ── Confidence capping — floor 15%, ceiling 85% ─────────────
    # Caps max edge at 35%. Prevents extreme model outputs from generating
    # misleading Kelly/EV values. Applied before direction/edge so all
    # downstream values reflect the capped probability.
    prob_over_raw  = prob_over_val  # preserve for suppression audit log
    prob_over_val  = cap_probability(prob_over_val)
    prob_under_val = 1 - prob_over_val

    direction = "OVER" if prob_over_val >= prob_under_val else "UNDER"
    eff_prob  = prob_over_val if direction == "OVER" else prob_under_val
    edge_pct  = round((eff_prob - 0.5) * 100, 2)

    # ── Step 3: Suppression filter ────────────────────────────────
    # Structural checks fire first. Signal-based checks only run when
    # no structural suppression applies.
    suppression_reason = None

    # Structural suppressions — stat has no model edge or known directional bias
    if stat_type in SUPPRESSED_STAT_TYPES:
        suppression_reason = "structural_no_signal"
    elif (stat_type, direction) in SUPPRESSED_STAT_DIRECTIONS:
        suppression_reason = "structural_underprice"

    if suppression_reason is None:
        # Layer 1 — no career history: n=0 and no prior avg (rookie / new signing)
        if shrink_weight == 0.0 and prior_avg is None:
            suppression_reason = "baseline_only"

        # Layer 2 — direction disagreement: median_pred and prob-based direction
        # land on opposite sides of the line. Tweedie and quantile model disagree
        # after blending — genuinely uncertain territory.
        elif median_blended is not None:
            median_dir = "OVER" if median_blended > line else "UNDER"
            mu_dir     = "OVER" if mu_blended     > line else "UNDER"
            if median_dir != direction or mu_dir != direction:
                suppression_reason = "direction_disagreement"

        # Layer 3 — below noise floor: |mu - line| is smaller than model MAE noise.
        # Both models agree on direction but the gap is too thin to trust.
        if suppression_reason is None and mu_blended is not None:
            min_gap = MIN_GAP.get(stat_type.upper(), 0.5)
            if abs(mu_blended - line) < min_gap or abs(median_blended - line) < min_gap:
                suppression_reason = "below_noise_floor"

    if suppression_reason:
        logger.info(
            f"Suppressed player={player_id} {stat_type} line={line} "
            f"mu_raw={mu_raw} mu_blended={mu_blended} median_blended={median_blended} "
            f"reason={suppression_reason}"
        )
        _log_suppressed(
            player_id, game_id, stat_type, line, suppression_reason,
            mu_raw, median_raw, mu_blended, median_blended,
            n_season_games, shrink_weight, prob_over_raw, direction,
        )

    # ── Tier assignment ───────────────────────────────────────────
    if suppression_reason:
        tier = "NONE"
    elif edge_pct >= 12:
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
        "player_id":          player_id,
        "game_id":            game_id,
        "stat_type":          stat_type,
        "line_score":         line,
        "model_prob":         round(prob_over_val, 4),
        "prob_under":         round(prob_under_val, 4),
        "floor_pred":         round(floor_pred,       2) if floor_pred    is not None else None,
        "median_pred":        round(median_pred,      2) if median_pred   is not None else None,
        "ceiling_pred":       round(ceiling_pred,     2) if ceiling_pred  is not None else None,
        "mu":                 round(mu,               3) if mu            is not None else None,
        "sigma":              round(sigma,            3) if sigma         is not None else None,
        "edge_pct":           edge_pct,
        "confidence_tier":    tier,
        "model_direction":    direction,
        "kelly_full":         k_full,
        "kelly_half":         k_half,
        "kelly_quarter":      k_quarter,
        "ev_per_unit":        ev,
        "model_version":      meta.get("version", "unknown"),
        "feature_json":       feat,
        "prop_line_id":       prop_line_id,
        "n_season_games":        n_season_games,
        "shrink_weight":         round(shrink_weight, 3),
        "suppression_reason":    suppression_reason,
        "feature_completeness":  "full" if game_id else "partial",
    }

    if store:
        with get_conn() as conn:
            cur = conn.execute("""
                INSERT OR IGNORE INTO predictions
                  (player_id, game_id, prop_line_id, stat_type, line_score,
                   model_prob, edge_pct, confidence_tier, model_direction,
                   kelly_full, kelly_half, kelly_quarter, ev_per_unit,
                   model_version, feature_json,
                   floor_pred, median_pred, ceiling_pred, mu, sigma,
                   feature_completeness, shrink_weight, n_season_games)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                player_id, game_id, prop_line_id, stat_type, line,
                result["model_prob"], edge_pct, tier, direction,
                k_full, k_half, k_quarter, ev,
                result["model_version"], json.dumps(feat),
                result["floor_pred"], result["median_pred"],
                result["ceiling_pred"], result["mu"], result["sigma"],
                result["feature_completeness"],
                result["shrink_weight"], result["n_season_games"],
            ))
            result["id"] = cur.lastrowid

    return result


def run_slate_predictions() -> list:
    """Run predictions for all standard PrizePicks lines within the upcoming display window."""
    results = []
    with get_conn() as conn:
        cur = conn.cursor()
        # Query lines fetched today with game_time in the next 2 days.
        # No JOIN to games — game_id is looked up separately so lines without
        # a scheduled game in the DB (e.g. tomorrow's games) are still predicted.
        cur.execute("""
            SELECT pl.id, pl.player_id, pl.stat_type, pl.line_score, pl.game_time,
                   COALESCE(pl.odds_type, 'standard') AS odds_type
            FROM prizepicks_lines pl
            WHERE date(pl.fetched_at) = date('now')
              AND pl.game_time > datetime('now', '-3 hours')
              AND pl.game_time < date('now', '+2 days') || 'T07:00:00'
              AND COALESCE(pl.odds_type, 'standard') = 'standard'
        """)
        lines = cur.fetchall()

    for line_row in lines:
        # Resolve game_id from games table — NULL is fine, predict_single handles it
        game_id = None
        if line_row["game_time"]:
            with get_conn() as conn:
                row = conn.execute("""
                    SELECT g.id FROM games g
                    JOIN players p ON p.team_id IN (g.home_team_id, g.away_team_id)
                    WHERE p.id = ? AND date(g.game_time) = date(?)
                    LIMIT 1
                """, (line_row["player_id"], line_row["game_time"])).fetchone()
                game_id = row["id"] if row else None

        try:
            pred = predict_single(
                player_id    = line_row["player_id"],
                game_id      = game_id,
                stat_type    = line_row["stat_type"],
                line         = float(line_row["line_score"]),
                prop_line_id = None,
            )
            results.append(pred)
        except Exception as e:
            logger.warning(f"Prediction skipped for line {line_row['id']}: {e}")

    # Refresh PP edges so the board reflects new predictions immediately
    try:
        _refresh_pp_edges()
    except Exception as e:
        logger.warning(f"Edge recompute after slate failed: {e}")

    return results


def _apply_agreement_filter(line_tolerance: float = 0.5):
    """
    Mark prizepicks_edges 'confirmed' when Underdog agrees on direction for the same
    player+stat within line_tolerance. Edges where Underdog has no line at all remain
    'unconfirmed' but are NOT suppressed — UD simply may not carry every prop.
    Called after each Underdog fetch cycle completes.
    """
    with get_conn() as conn:
        conn.execute("""
            UPDATE prizepicks_edges SET agreement_status = 'unconfirmed'
            WHERE game_time > datetime('now', '-3 hours')
              AND game_time < date('now', '+2 days') || 'T07:00:00'
        """)
        conn.execute("""
            UPDATE prizepicks_edges SET agreement_status = 'confirmed'
            WHERE game_time > datetime('now', '-3 hours')
              AND game_time < date('now', '+2 days') || 'T07:00:00'
              AND id IN (
                  SELECT pe.id FROM prizepicks_edges pe
                  JOIN underdog_edges ue
                    ON ue.player_id       = pe.player_id
                   AND ue.stat_type       = pe.stat_type
                   AND ABS(ue.line_score - pe.line_score) <= ?
                   AND ue.model_direction = pe.model_direction
                   AND ue.game_time > datetime('now', '-3 hours')
                   AND ue.game_time < date('now', '+2 days') || 'T07:00:00'
              )
        """, (line_tolerance,))
        cur = conn.execute("""
            SELECT
                SUM(CASE WHEN agreement_status = 'confirmed'   THEN 1 ELSE 0 END) AS confirmed,
                SUM(CASE WHEN agreement_status = 'unconfirmed' THEN 1 ELSE 0 END) AS unconfirmed
            FROM prizepicks_edges
            WHERE game_time > datetime('now', '-3 hours')
              AND game_time < date('now', '+2 days') || 'T07:00:00'
        """)
        counts = cur.fetchone()
    logger.info(
        f"Agreement filter: {counts['confirmed']} confirmed, "
        f"{counts['unconfirmed']} unconfirmed edges"
    )


def _refresh_pp_edges():
    """Recompute prizepicks_edges from lines fetched today within the display window."""
    from etl.prizepicks_client import compute_edges

    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT pl.id AS line_id, pl.player_id, pl.stat_type,
                   pl.line_score AS line, pl.game_time,
                   COALESCE(pl.odds_type, 'standard') AS odds_type
            FROM prizepicks_lines pl
            WHERE date(pl.fetched_at) = date('now')
              AND pl.game_time > datetime('now', '-3 hours')
              AND pl.game_time < date('now', '+2 days') || 'T07:00:00'
        """)
        rows = cur.fetchall()
        stored = [dict(r) for r in rows]

        # Clear stale edges within the window before recomputing
        conn.execute("""
            DELETE FROM prizepicks_edges
            WHERE game_time > datetime('now', '-3 hours')
              AND game_time < date('now', '+2 days') || 'T07:00:00'
        """)

    if stored:
        compute_edges(stored)
        logger.info(f"Refreshed PP edges for {len(stored)} lines")

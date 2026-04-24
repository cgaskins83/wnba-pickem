"""
Walk-forward historical backtest — populates pick_results with source='backtest'.

For every (player, game, stat_type) in the DB where the game is final:
  1. Compute the player's L5 average BEFORE that game as a proxy line
     (approximates what a sportsbook would have offered)
  2. Build features as they would have been on game day (build_feature_row
     already excludes the current game from rolling calculations)
  3. Run the current model and compute p_over / p_under
  4. Compare to actual outcome and store HIT/MISS in pick_results

This gives the calibration layer real data without needing historical odds.
Proxy lines won't be exact — PrizePicks typically sets near L10 avg — but
they're good enough to measure whether the model's high-edge calls actually
hit more often than low-edge calls.

Run via:  POST /api/backtest/run
Or CLI:   python -m etl.backtest
"""
import math
import logging
import pandas as pd

from db import get_conn
from ml.features import STAT_COL_MAP, FEATURE_COLUMNS, build_feature_row
from ml.trainer import load_model
from ml.prob_utils import p_over, p_under

logger = logging.getLogger(__name__)

_TIER_THRESHOLDS = [("A", 9.0), ("B", 5.0), ("C", 3.0), ("NONE", 0.0)]

def _get_tier(edge_pct: float) -> str:
    for name, threshold in _TIER_THRESHOLDS:
        if edge_pct >= threshold:
            return name
    return "NONE"


def _get_l5_proxy_line(conn, player_id: int, game_id: int, col: str) -> float | None:
    """L5 average of `col` in games strictly before game_id, blowout/injury excluded."""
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


def run_backtest(overwrite: bool = False) -> dict:
    """
    Walk-forward backtest over all final games in the DB.
    Returns summary counts.
    """
    # Pre-load all models once
    models = {stat: load_model(stat) for stat in STAT_COL_MAP}
    missing_models = [s for s, m in models.items() if m is None]
    if missing_models:
        logger.warning(f"No trained models for: {missing_models} — these stats will be skipped")

    with get_conn() as conn:
        cur = conn.cursor()
        # All distinct player/game combos from final games, ordered chronologically
        cur.execute("""
            SELECT DISTINCT pl.player_id, pl.game_id, g.game_time
            FROM player_logs pl
            JOIN games g ON g.id = pl.game_id
            WHERE g.status = 'final'
              AND pl.exclude_injury_out = 0
            ORDER BY g.game_time
        """)
        combos = cur.fetchall()

    logger.info(f"Backtest: {len(combos)} player/game combos to process")

    stored = skipped = errors = 0

    for combo in combos:
        player_id = combo["player_id"]
        game_id   = combo["game_id"]

        for stat_type, col in STAT_COL_MAP.items():
            model = models.get(stat_type)
            if model is None:
                continue

            with get_conn() as conn:
                # Skip if already backtested (unless overwrite)
                if not overwrite:
                    row = conn.execute("""
                        SELECT 1 FROM pick_results
                        WHERE player_id = ? AND game_id = ?
                          AND stat_type = ? AND source = 'backtest'
                    """, (player_id, game_id, stat_type)).fetchone()
                    if row:
                        skipped += 1
                        continue

                # Get actual value
                actual_row = conn.execute(f"""
                    SELECT {col} AS val FROM player_logs
                    WHERE player_id = ? AND game_id = ?
                      AND exclude_blowout = 0
                """, (player_id, game_id)).fetchone()
                if not actual_row or actual_row["val"] is None:
                    continue
                actual_val = float(actual_row["val"])

                # Proxy line = L5 avg before this game
                proxy_line = _get_l5_proxy_line(conn, player_id, game_id, col)
                if proxy_line is None:
                    continue  # not enough history

            # Build features as of game day (game excluded from rolling window)
            try:
                feat = build_feature_row(player_id, game_id, stat_type, proxy_line)
            except Exception:
                continue

            X = pd.DataFrame([feat])[FEATURE_COLUMNS].fillna(0)

            try:
                # LightGBM bundle path
                if isinstance(model, dict) and "tweedie" in model:
                    mu    = float(model["tweedie"].predict(X)[0])
                    mu    = max(mu, 0.01)
                    phi   = float(model.get("phi", 2.5))
                    sigma = math.sqrt(max(phi * mu, 0.01))
                    prob_over_val  = p_over(mu, proxy_line, sigma)
                    prob_under_val = p_under(mu, proxy_line, sigma)
                else:
                    # Legacy sklearn GBC
                    prob_over_val  = float(model.predict_proba(X)[0][1])
                    prob_under_val = 1 - prob_over_val

                direction = "OVER" if prob_over_val >= prob_under_val else "UNDER"
                eff_prob  = prob_over_val if direction == "OVER" else prob_under_val
                edge_pct  = round((eff_prob - 0.5) * 100, 2)
                tier      = _get_tier(edge_pct)

                if direction == "OVER":
                    result = "HIT" if actual_val >= proxy_line else "MISS"
                else:
                    result = "HIT" if actual_val < proxy_line else "MISS"

            except Exception as e:
                logger.debug(f"Backtest predict failed pid={player_id} gid={game_id} {stat_type}: {e}")
                errors += 1
                continue

            with get_conn() as conn:
                conn.execute("""
                    INSERT OR IGNORE INTO pick_results
                      (player_id, game_id, stat_type, line_score, actual_stat,
                       model_direction, result, edge_pct, tier,
                       model_prob, source)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """, (
                    player_id, game_id, stat_type, proxy_line, actual_val,
                    direction, result, edge_pct, tier,
                    round(prob_over_val, 4), "backtest",
                ))
                stored += 1

    logger.info(f"Backtest complete: {stored} stored, {skipped} skipped, {errors} errors")
    return {"stored": stored, "skipped": skipped, "errors": errors}


if __name__ == "__main__":
    import sys, os, logging
    sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    result = run_backtest()
    print(result)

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


# Maps stat column → opponent defense rank column in team_defense_ratings
_RANK_COL = {
    "points":      "opp_pts_rank",
    "rebounds":    "opp_reb_rank",
    "assists":     "opp_ast_rank",
    "threes_made": "opp_3pm_rank",
    "steals":      "opp_stl_rank",
    "blocks":      "opp_blk_rank",
    "pra":         "opp_pts_rank",
    "pr":          "opp_pts_rank",
    "pa":          "opp_pts_rank",
}


def _get_sharp_proxy_line(conn, player_id: int, game_id: int, col: str) -> float | None:
    """
    Market-mimicking proxy line — sharper than raw L5 avg.

    Steps:
      1. Weighted recency blend: 50% L3 + 30% L5 + 20% L10
      2. Vig regression: pull 15% back toward current-season average
         (books regress hot/cold streaks toward the mean)
      3. Home/away split: blend 10% toward player's home or away avg
         (only applied when 5+ games of that type exist)
      4. Opponent defense adjustment: ±3% based on opponent's rank
         (rank 1 = best defense → lower line; rank 12 = worst → higher)

    All data is strictly before game_id — no lookahead.
    """
    # ── Step 1: weighted recency blend ─────────────────────────────
    cur = conn.execute(f"""
        SELECT pl.{col} AS val, pl.is_home, g.season
        FROM player_logs pl
        JOIN games g ON g.id = pl.game_id
        WHERE pl.player_id = ?
          AND g.id < ?
          AND pl.exclude_blowout = 0
          AND pl.exclude_injury_out = 0
          AND pl.{col} IS NOT NULL
        ORDER BY g.game_time DESC
        LIMIT 10
    """, (player_id, game_id))
    rows = cur.fetchall()

    if len(rows) < 3:
        return None

    vals   = [float(r["val"]) for r in rows]
    season = rows[0]["season"]

    l3  = sum(vals[:3]) / 3
    l5  = sum(vals[:5]) / 5  if len(vals) >= 5  else l3
    l10 = sum(vals[:10]) / 10 if len(vals) >= 10 else l5

    if len(vals) >= 10:
        base = 0.50 * l3 + 0.30 * l5 + 0.20 * l10
    elif len(vals) >= 5:
        base = 0.60 * l3 + 0.40 * l5
    else:
        base = l3

    # ── Step 2: vig regression toward season average ───────────────
    row2 = conn.execute(f"""
        SELECT AVG(pl.{col}) AS season_avg
        FROM player_logs pl
        JOIN games g ON g.id = pl.game_id
        WHERE pl.player_id = ?
          AND g.id < ?
          AND g.season = ?
          AND pl.exclude_blowout = 0
          AND pl.{col} IS NOT NULL
    """, (player_id, game_id, season)).fetchone()

    season_avg = float(row2["season_avg"]) if row2 and row2["season_avg"] else base
    REGRESSION = 0.15
    base = season_avg + (base - season_avg) * (1 - REGRESSION)

    # ── Step 3: home/away split adjustment ─────────────────────────
    game_row = conn.execute("""
        SELECT pl.is_home
        FROM player_logs pl
        WHERE pl.player_id = ? AND pl.game_id = ?
    """, (player_id, game_id)).fetchone()

    if game_row and game_row["is_home"] is not None:
        is_home = game_row["is_home"]
        ha = conn.execute(f"""
            SELECT
                AVG(CASE WHEN pl.is_home = 1 THEN pl.{col} END) AS home_avg,
                AVG(CASE WHEN pl.is_home = 0 THEN pl.{col} END) AS away_avg,
                COUNT(CASE WHEN pl.is_home = 1 THEN 1 END)      AS home_n,
                COUNT(CASE WHEN pl.is_home = 0 THEN 1 END)      AS away_n
            FROM player_logs pl
            JOIN games g ON g.id = pl.game_id
            WHERE pl.player_id = ?
              AND g.id < ?
              AND pl.{col} IS NOT NULL
              AND pl.exclude_blowout = 0
        """, (player_id, game_id)).fetchone()

        if ha:
            if is_home and ha["home_avg"] and (ha["home_n"] or 0) >= 5:
                base = base * 0.90 + float(ha["home_avg"]) * 0.10
            elif not is_home and ha["away_avg"] and (ha["away_n"] or 0) >= 5:
                base = base * 0.90 + float(ha["away_avg"]) * 0.10

    # ── Step 4: opponent defensive rank adjustment ─────────────────
    rank_col = _RANK_COL.get(col)
    if rank_col:
        opp_row = conn.execute("""
            SELECT pl.opponent_id AS opp_team_id, g.season
            FROM player_logs pl
            JOIN games g ON g.id = pl.game_id
            WHERE pl.player_id = ? AND pl.game_id = ?
        """, (player_id, game_id)).fetchone()

        if opp_row and opp_row["opp_team_id"]:
            drtg = conn.execute(f"""
                SELECT {rank_col} AS rank
                FROM team_defense_ratings
                WHERE team_id = ? AND season = ?
                ORDER BY as_of_date DESC LIMIT 1
            """, (opp_row["opp_team_id"], opp_row["season"])).fetchone()

            if drtg and drtg["rank"]:
                # rank 1 = best defense → reduce line; rank 12 = worst → increase
                # normalize rank to [-1, 1]; ±3% adjustment at extremes
                n_teams = 12.0
                norm    = (float(drtg["rank"]) - (n_teams + 1) / 2) / ((n_teams - 1) / 2)
                base   += base * 0.03 * norm

    return round(max(base, 0.0), 2)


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

                # Proxy line — sharp market-mimicking formula
                proxy_line = _get_sharp_proxy_line(conn, player_id, game_id, col)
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

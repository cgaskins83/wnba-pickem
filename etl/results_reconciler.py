"""
Nightly results reconciliation.
Matches pick edges to actual box score stats and writes to pick_results.
Runs at 2am ET via APScheduler.
"""
import logging
from datetime import date, timedelta
from db import get_conn

logger = logging.getLogger(__name__)

STAT_COL_MAP = {
    "PTS": "points",
    "REB": "rebounds",
    "AST": "assists",
    "STL": "steals",
    "BLK": "blocks",
    "3PM": "threes_made",
    "PRA": "pra",
    "PR": "pr",
    "PA": "pa",
}


def reconcile_date(target_date: date = None):
    if target_date is None:
        target_date = date.today() - timedelta(days=1)

    logger.info(f"Reconciling results for {target_date}")

    with get_conn() as conn:
        cur = conn.cursor()

        # Get all edges from that date not yet settled
        cur.execute("""
            SELECT pe.id, pe.player_id, pe.stat_type, pe.line_score,
                   pe.model_direction, pe.edge_pct, pe.tier,
                   pl.game_id
            FROM prizepicks_edges pe
            JOIN prizepicks_lines pl ON pl.id = pe.prizepicks_line_id
            JOIN games g ON g.id = pl.game_id
            WHERE DATE(pe.game_time) = %s
              AND pe.id NOT IN (SELECT edge_id FROM pick_results WHERE edge_id IS NOT NULL)
              AND g.status = 'final'
        """, (target_date,))
        edges = cur.fetchall()

        settled = 0
        for edge in edges:
            col = STAT_COL_MAP.get(edge["stat_type"])
            if not col:
                continue

            # Get actual stat from player_logs
            cur.execute(f"""
                SELECT {col} AS actual FROM player_logs
                WHERE player_id = %s AND game_id = %s
            """, (edge["player_id"], edge["game_id"]))
            log = cur.fetchone()
            if not log or log["actual"] is None:
                continue

            actual = float(log["actual"])
            line = float(edge["line_score"])
            direction = edge["model_direction"]

            # Did the model direction hit?
            if direction == "OVER":
                result = "HIT" if actual >= line else "MISS"
            else:
                result = "HIT" if actual < line else "MISS"

            # CLV delta — closing line vs pick line (from prop_lines if available)
            cur.execute("""
                SELECT closing_line FROM prop_lines
                WHERE player_id = %s AND stat_type = %s
                  AND ABS(line_score - %s) < 0.5
                ORDER BY created_at DESC LIMIT 1
            """, (edge["player_id"], edge["stat_type"], line))
            clv_row = cur.fetchone()
            clv_delta = None
            if clv_row and clv_row["closing_line"]:
                clv_delta = float(clv_row["closing_line"]) - line
                if direction == "UNDER":
                    clv_delta = -clv_delta

            cur.execute("""
                INSERT INTO pick_results
                  (edge_id, player_id, stat_type, line_score, actual_stat,
                   model_direction, result, edge_pct, tier, clv_delta)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT DO NOTHING
            """, (
                edge["id"], edge["player_id"], edge["stat_type"], line, actual,
                direction, result, edge["edge_pct"], edge["tier"], clv_delta
            ))
            settled += 1

        cur.execute("""
            INSERT INTO system_status (key, value, updated_at) VALUES ('last_results_reconcile', NOW()::text, NOW())
            ON CONFLICT (key) DO UPDATE SET value = NOW()::text, updated_at = NOW()
        """)

    logger.info(f"Reconciled {settled} picks for {target_date}")
    return settled

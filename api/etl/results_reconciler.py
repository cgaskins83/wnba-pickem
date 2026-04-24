"""
Nightly results reconciliation — SQLite version.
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
    "PR":  "pr",
    "PA":  "pa",
}


def reconcile_date(target_date: date = None) -> int:
    if target_date is None:
        target_date = date.today() - timedelta(days=1)

    logger.info(f"Reconciling results for {target_date}")

    with get_conn() as conn:
        cur = conn.cursor()

        cur.execute("""
            SELECT pe.id, pe.player_id, pe.stat_type, pe.line_score,
                   pe.model_direction, pe.edge_pct, pe.tier,
                   ppl.game_id
            FROM prizepicks_edges pe
            JOIN prizepicks_lines ppl ON ppl.id = pe.prizepicks_line_id
            JOIN games g ON g.id = ppl.game_id
            WHERE date(pe.game_time) = ?
              AND pe.id NOT IN (SELECT edge_id FROM pick_results WHERE edge_id IS NOT NULL)
              AND g.status = 'final'
        """, (target_date.isoformat(),))
        edges = cur.fetchall()

        settled = 0
        for edge in edges:
            col = STAT_COL_MAP.get(edge["stat_type"])
            if not col:
                continue

            cur.execute(f"""
                SELECT {col} AS actual FROM player_logs
                WHERE player_id = ? AND game_id = ?
            """, (edge["player_id"], edge["game_id"]))
            log = cur.fetchone()
            if not log or log["actual"] is None:
                continue

            actual    = float(log["actual"])
            line      = float(edge["line_score"])
            direction = edge["model_direction"]

            if direction == "OVER":
                result = "HIT" if actual >= line else "MISS"
            else:
                result = "HIT" if actual < line else "MISS"

            # CLV delta
            cur.execute("""
                SELECT closing_line FROM prop_lines
                WHERE player_id = ? AND stat_type = ?
                  AND ABS(line_score - ?) < 0.5
                ORDER BY created_at DESC LIMIT 1
            """, (edge["player_id"], edge["stat_type"], line))
            clv_row   = cur.fetchone()
            clv_delta = None
            if clv_row and clv_row["closing_line"]:
                clv_delta = float(clv_row["closing_line"]) - line
                if direction == "UNDER":
                    clv_delta = -clv_delta

            conn.execute("""
                INSERT OR IGNORE INTO pick_results
                  (edge_id, player_id, stat_type, line_score, actual_stat,
                   model_direction, result, edge_pct, tier, clv_delta)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                edge["id"], edge["player_id"], edge["stat_type"],
                line, actual, direction, result,
                edge["edge_pct"], edge["tier"], clv_delta,
            ))
            settled += 1

        conn.execute("""
            INSERT INTO system_status (key, value, updated_at)
            VALUES ('last_results_reconcile', ?, datetime('now'))
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, (target_date.isoformat(),))

    logger.info(f"Reconciled {settled} picks for {target_date}")
    return settled

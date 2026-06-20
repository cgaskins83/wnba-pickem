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


def _settle_edges(conn, edges, source: str) -> int:
    cur = conn.cursor()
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
              (edge_id, player_id, game_id, stat_type, line_score, actual_stat,
               model_direction, result, edge_pct, tier, model_prob, clv_delta, source, odds_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            edge["id"], edge["player_id"], edge["game_id"], edge["stat_type"],
            line, actual, direction, result,
            edge["edge_pct"], edge["tier"], edge.get("model_prob"), clv_delta, source,
            edge["odds_type"],
        ))
        settled += 1

    return settled


def _sync_prop_lines(conn, target_date: date) -> None:
    conn.execute("""
        INSERT OR IGNORE INTO prop_lines (player_id, game_id, source, stat_type, line_score)
        SELECT DISTINCT pl.player_id, g.id, 'prizepicks', pl.stat_type, pl.line_score
        FROM prizepicks_lines pl
        JOIN player_logs plog ON plog.player_id = pl.player_id
        JOIN games g ON g.id = plog.game_id
          AND date(g.game_time) = date(pl.game_time)
          AND g.status = 'final'
          AND date(g.game_time) = ?
    """, (target_date.isoformat(),))


def _settle_slate_picks(conn, target_date: date) -> int:
    """
    Settle pending slate_picks whose game finished on target_date.

    Logic mirrors _settle_edges:
      - OVER  → 'hit' if actual >= line, else 'miss'
      - UNDER → 'hit' if actual <  line, else 'miss'

    After settling individual picks, update each parent slate:
      - 'win'  if every pick in the slate hit  (and at least one pick exists)
      - 'loss' otherwise
    Then write slates.payout = stake_total * payout_mult for wins.
    """
    cur = conn.cursor()
    settled = 0

    # Fetch pending slate_picks whose game is now final
    cur.execute("""
        SELECT sp.id, sp.slate_id, sp.player_id, sp.game_id,
               sp.stat_type, sp.line_score, sp.direction
        FROM slate_picks sp
        JOIN games g ON g.id = sp.game_id
        WHERE sp.result = 'pending'
          AND g.status = 'final'
          AND date(g.game_time) = ?
    """, (target_date.isoformat(),))
    pending_picks = cur.fetchall()

    for pick in pending_picks:
        col = STAT_COL_MAP.get(pick["stat_type"])
        if not col:
            logger.warning(
                f"[slate_settle] Unknown stat_type '{pick['stat_type']}' on slate_pick {pick['id']} — skipping"
            )
            continue

        cur.execute(f"""
            SELECT {col} AS actual FROM player_logs
            WHERE player_id = ? AND game_id = ?
        """, (pick["player_id"], pick["game_id"]))
        log = cur.fetchone()
        if not log or log["actual"] is None:
            continue  # log not yet ingested — will settle on next run

        actual    = float(log["actual"])
        line      = float(pick["line_score"])
        direction = pick["direction"]  # stored as 'OVER' or 'UNDER'

        if direction == "OVER":
            result = "hit" if actual >= line else "miss"
        else:
            result = "hit" if actual < line else "miss"

        conn.execute("""
            UPDATE slate_picks
               SET actual_stat = ?, result = ?
             WHERE id = ?
        """, (actual, result, pick["id"]))
        settled += 1

    # After individual picks are settled, update parent slates whose
    # all picks are now resolved (no 'pending' picks remaining).
    cur.execute("""
        SELECT DISTINCT sp.slate_id
        FROM slate_picks sp
        JOIN games g ON g.id = sp.game_id
        WHERE g.status = 'final'
          AND date(g.game_time) = ?
    """, (target_date.isoformat(),))
    affected_slate_ids = [row["slate_id"] for row in cur.fetchall()]

    for slate_id in affected_slate_ids:
        # Count picks by result for this slate
        cur.execute("""
            SELECT
                COUNT(*)                                                  AS total,
                COALESCE(SUM(CASE WHEN result = 'pending' THEN 1 ELSE 0 END), 0) AS pending_count,
                COALESCE(SUM(CASE WHEN result = 'miss'    THEN 1 ELSE 0 END), 0) AS miss_count
            FROM slate_picks WHERE slate_id = ?
        """, (slate_id,))
        counts = cur.fetchone()

        if counts is None or counts["total"] == 0:
            continue  # slate has no picks — leave pending

        if counts["pending_count"] > 0:
            continue  # not all picks settled yet

        # All picks resolved — determine slate outcome
        slate_result = "loss" if counts["miss_count"] > 0 else "win"

        cur.execute(
            "SELECT stake_total, payout_mult FROM slates WHERE id = ?",
            (slate_id,)
        )
        slate_row = cur.fetchone()
        if slate_row is None:
            continue

        payout = (
            round(float(slate_row["stake_total"]) * float(slate_row["payout_mult"]), 2)
            if slate_result == "win"
            else 0.0
        )

        conn.execute("""
            UPDATE slates SET result = ?, payout = ? WHERE id = ?
        """, (slate_result, payout, slate_id))
        logger.info(f"[slate_settle] Slate {slate_id} settled → {slate_result} (payout={payout})")

    return settled


def reconcile_date(target_date: date = None) -> int:
    if target_date is None:
        target_date = date.today() - timedelta(days=1)

    logger.info(f"Reconciling results for {target_date}")

    with get_conn() as conn:
        cur = conn.cursor()

        # PrizePicks edges
        cur.execute("""
            SELECT pe.id, pe.player_id, pe.stat_type, pe.line_score,
                   pe.model_direction, pe.model_prob, pe.edge_pct, pe.tier, pe.game_id,
                   COALESCE(pe.odds_type, 'unknown') AS odds_type
            FROM prizepicks_edges pe
            JOIN games g ON g.id = pe.game_id
            WHERE date(datetime(pe.game_time, '-7 hours')) = ?
              AND pe.id NOT IN (SELECT edge_id FROM pick_results WHERE edge_id IS NOT NULL)
              AND g.status = 'final'
        """, (target_date.isoformat(),))
        pp_edges = cur.fetchall()

        # Underdog edges
        cur.execute("""
            SELECT ue.id, ue.player_id, ue.stat_type, ue.line_score,
                   ue.model_direction, ue.model_prob, ue.edge_pct, ue.tier, ue.game_id,
                   'unknown' AS odds_type
            FROM underdog_edges ue
            JOIN games g ON g.id = ue.game_id
            WHERE date(datetime(ue.game_time, '-7 hours')) = ?
              AND ue.id NOT IN (SELECT edge_id FROM pick_results WHERE edge_id IS NOT NULL)
              AND g.status = 'final'
        """, (target_date.isoformat(),))
        ud_edges = cur.fetchall()

        settled  = _settle_edges(conn, pp_edges, 'live')
        settled += _settle_edges(conn, ud_edges, 'live_underdog')

        # Settle manual slate picks logged via /api/slates
        settled += _settle_slate_picks(conn, target_date)

        _sync_prop_lines(conn, target_date)

        conn.execute("""
            INSERT INTO system_status (key, value, updated_at)
            VALUES ('last_results_reconcile', ?, datetime('now'))
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, (target_date.isoformat(),))

    logger.info(f"Reconciled {settled} picks for {target_date}")
    return settled

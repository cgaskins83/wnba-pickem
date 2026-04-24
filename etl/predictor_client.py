"""Thin client to call the ML service from ETL."""
import os
import httpx
import logging
from db import get_conn

logger = logging.getLogger(__name__)
ML_URL = os.getenv("ML_SERVICE_URL", "http://ml-service:8000")


def get_latest_prediction(player_id: int, stat_type: str, line: float) -> dict | None:
    """Fetch the most recent prediction from DB, or call ML service if stale."""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT model_prob, model_direction, edge_pct, confidence_tier
            FROM predictions
            WHERE player_id = %s AND stat_type = %s
              AND ABS(line_score - %s) < 0.5
            ORDER BY created_at DESC
            LIMIT 1
        """, (player_id, stat_type, line))
        row = cur.fetchone()
        if row:
            return dict(row)

    # Need to run prediction — find today's game for this player
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT g.id FROM games g
            JOIN players p ON p.team_id IN (g.home_team_id, g.away_team_id)
            WHERE p.id = %s AND DATE(g.game_time) = CURRENT_DATE
            LIMIT 1
        """, (player_id,))
        game = cur.fetchone()

    if not game:
        return None

    try:
        r = httpx.post(f"{ML_URL}/predict", json={
            "player_id": player_id,
            "game_id": game["id"],
            "stat_type": stat_type,
            "line_score": line,
            "store": True,
        }, timeout=15)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        logger.warning(f"ML prediction call failed: {e}")
        return None

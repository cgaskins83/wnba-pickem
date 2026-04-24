from fastapi import APIRouter
from db import get_conn

router = APIRouter()


@router.get("/health")
def health():
    try:
        with get_conn() as conn:
            conn.execute("SELECT 1")
        return {"status": "ok", "db": "connected"}
    except Exception as e:
        return {"status": "error", "db": str(e)}


@router.get("/coverage")
def data_coverage():
    """Historical data coverage by season — used by ModelHealth page."""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT
                g.season,
                COUNT(DISTINCT g.id)  AS games,
                COUNT(pl.id)          AS player_logs,
                MIN(date(g.game_time)) AS first_game,
                MAX(date(g.game_time)) AS last_game
            FROM games g
            JOIN player_logs pl ON pl.game_id = g.id
            WHERE g.status = 'final'
            GROUP BY g.season
            ORDER BY g.season
        """)
        rows = cur.fetchall()
    return [dict(r) for r in rows]

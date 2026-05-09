from fastapi import APIRouter, Query, BackgroundTasks
from db import get_conn

router = APIRouter()


@router.get("/games")
def list_games(days: int = Query(7, le=30)):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT g.id, g.espn_id, g.game_time, g.status,
                   g.home_score, g.away_score, g.pace,
                   g.home_implied_total, g.away_implied_total,
                   ht.name AS home_team, ht.abbreviation AS home_abbr,
                   at2.name AS away_team, at2.abbreviation AS away_abbr
            FROM games g
            JOIN teams ht  ON ht.id  = g.home_team_id
            JOIN teams at2 ON at2.id = g.away_team_id
            WHERE g.game_time >= datetime('now', '-' || ? || ' days')
            ORDER BY g.game_time DESC
        """, (days,))
        rows = cur.fetchall()

    return [dict(r) for r in rows]


@router.get("/games/today")
def today_games():
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT g.id, g.espn_id, g.game_time, g.status,
                   g.home_score, g.away_score,
                   ht.name AS home_team, ht.abbreviation AS home_abbr,
                   at2.name AS away_team, at2.abbreviation AS away_abbr
            FROM games g
            JOIN teams ht  ON ht.id  = g.home_team_id
            JOIN teams at2 ON at2.id = g.away_team_id
            WHERE g.game_time >= date('now') || 'T00:00:00'
              AND g.game_time <  date('now', '+1 day') || 'T07:00:00'
            ORDER BY g.game_time
        """)
        rows = cur.fetchall()

    return [dict(r) for r in rows]


@router.post("/games/reingest-date")
def reingest_date(background_tasks: BackgroundTasks, date_str: str = Query(..., description="YYYYMMDD")):
    """
    Force re-fetch a specific date from ESPN (clears cached ingest marker first).
    Use this when games are rescheduled and the board is missing them.
    """
    from etl.espn_client import ingest_date
    from etl.espn_client import CURRENT_SEASON

    def _run():
        with get_conn() as conn:
            conn.execute("DELETE FROM ingestion_progress WHERE date_str = ?", (date_str,))
        ingest_date(date_str, CURRENT_SEASON, throttle=0.3)

    background_tasks.add_task(_run)
    return {"status": "started", "date": date_str, "note": "Re-ingesting from ESPN in background — refresh the board in ~30s"}


@router.get("/games/{game_id}")
def get_game(game_id: int):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT g.*, ht.name AS home_team, ht.abbreviation AS home_abbr,
                   at2.name AS away_team, at2.abbreviation AS away_abbr
            FROM games g
            JOIN teams ht  ON ht.id  = g.home_team_id
            JOIN teams at2 ON at2.id = g.away_team_id
            WHERE g.id = ?
        """, (game_id,))
        row = cur.fetchone()

    if not row:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Game not found")
    return dict(row)

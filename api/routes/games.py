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
            WHERE g.game_time > datetime('now', '-3 hours')
              AND g.game_time <  date('now', '+2 days') || 'T07:00:00'
              AND g.status != 'final'
            ORDER BY g.game_time
        """)
        rows = cur.fetchall()

    return [dict(r) for r in rows]


@router.post("/games/sync-schedule")
def sync_schedule(background_tasks: BackgroundTasks, date_str: str = Query(..., description="YYYYMMDD")):
    """
    Fetch scheduled games for a date from ESPN and upsert into DB.
    Safe: only touches the games table, never player_logs or ingestion_progress.
    Use this when games are rescheduled and the board is missing them.
    """
    from datetime import datetime
    from etl.espn_client import fetch_scoreboard, upsert_team, upsert_game, CURRENT_SEASON

    def _run():
        try:
            data = fetch_scoreboard(date_str)
            events = data.get("events", [])
            with get_conn() as conn:
                for event in events:
                    comp         = event["competitions"][0]
                    game_espn_id = event["id"]
                    game_time    = datetime.fromisoformat(
                        comp["date"].replace("Z", "+00:00")
                    ).isoformat()
                    state      = comp.get("status", {}).get("type", {}).get("state", "pre")
                    status_map = {"pre": "scheduled", "in": "in_progress", "post": "final"}
                    status     = status_map.get(state, "scheduled")
                    home_comp  = next(c for c in comp["competitors"] if c["homeAway"] == "home")
                    away_comp  = next(c for c in comp["competitors"] if c["homeAway"] == "away")
                    home_id = upsert_team(conn, home_comp["team"]["id"],
                                         home_comp["team"]["displayName"],
                                         home_comp["team"]["abbreviation"])
                    away_id = upsert_team(conn, away_comp["team"]["id"],
                                         away_comp["team"]["displayName"],
                                         away_comp["team"]["abbreviation"])
                    upsert_game(conn, game_espn_id, home_id, away_id,
                                game_time, CURRENT_SEASON, status)
        except Exception as e:
            import logging
            logging.getLogger(__name__).error(f"sync_schedule failed for {date_str}: {e}")

    background_tasks.add_task(_run)
    return {"status": "started", "date": date_str, "note": "Syncing games from ESPN — refresh board in ~15s"}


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

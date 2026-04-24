from fastapi import APIRouter, BackgroundTasks
from pydantic import BaseModel
from typing import Optional, List
from db import get_conn

router = APIRouter()


class SettingsUpdate(BaseModel):
    bankroll: Optional[float] = None
    kelly_fraction: Optional[float] = None
    alert_threshold: Optional[float] = None
    platforms: Optional[List[str]] = None


@router.get("/settings")
def get_settings():
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM user_settings WHERE id = 1")
        row = cur.fetchone()
    if not row:
        return {}
    d = dict(row)
    import json
    try:
        d["platforms"] = json.loads(d.get("platforms") or '["prizepicks"]')
    except Exception:
        d["platforms"] = ["prizepicks"]
    return d


@router.patch("/settings")
def update_settings(body: SettingsUpdate):
    import json
    updates = {}
    if body.bankroll is not None:
        updates["bankroll"] = body.bankroll
    if body.kelly_fraction is not None:
        updates["kelly_fraction"] = body.kelly_fraction
    if body.alert_threshold is not None:
        updates["alert_threshold"] = body.alert_threshold
    if body.platforms is not None:
        updates["platforms"] = json.dumps(body.platforms)

    if not updates:
        return get_settings()

    set_clause = ", ".join(f"{k} = ?" for k in updates)
    params = list(updates.values())

    with get_conn() as conn:
        conn.execute(
            f"UPDATE user_settings SET {set_clause}, updated_at = datetime('now') WHERE id = 1",
            params,
        )

    return get_settings()


@router.post("/admin/sync-teams")
def sync_teams():
    """Pull current WNBA team list from ESPN and upsert. Fixes wrong seed IDs."""
    from etl.espn_client import sync_teams_from_espn
    count = sync_teams_from_espn()
    return {"teams_upserted": count}


@router.post("/admin/sync-rosters")
def sync_rosters():
    """
    Pull current rosters from ESPN for all teams.
    Marks players no longer on any roster as INACTIVE.
    """
    from etl.espn_client import sync_rosters_from_espn
    result = sync_rosters_from_espn()
    return result


@router.post("/admin/compute-team-stats")
def compute_team_stats():
    """
    Calculate team defense ratings (drtg, opp_pts_rank) and game implied totals
    from existing game scores in the DB. Run once after historical load.
    """
    from etl.espn_client import compute_team_defense_ratings, update_game_implied_totals
    drtg_rows  = compute_team_defense_ratings()
    games_upd  = update_game_implied_totals()
    return {"defense_ratings_upserted": drtg_rows, "games_updated": games_upd}


@router.post("/admin/reindex-box-scores")
def reindex_box_scores(background_tasks: BackgroundTasks):
    """
    Re-fetch all ESPN box scores to fix field parsing (3PM, FGM, FGA, FTM, FTA).
    WARNING: This deletes and re-ingests all player_logs. Takes 20-60 minutes.
    """
    def _run():
        from etl.espn_client import reindex_box_scores as _reindex
        import logging
        logging.getLogger(__name__).info("Box score reindex started")
        result = _reindex()
        logging.getLogger(__name__).info(f"Box score reindex done: {result}")

    background_tasks.add_task(_run)
    return {"status": "started", "note": "Re-ingesting all box scores in background. Check /api/status for progress."}


@router.get("/status")
def system_status():
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT key, value, updated_at FROM system_status")
        rows = cur.fetchall()
    return {r["key"]: {"value": r["value"], "updated_at": r["updated_at"]} for r in rows}

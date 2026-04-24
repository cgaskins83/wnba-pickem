from fastapi import APIRouter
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


@router.get("/status")
def system_status():
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT key, value, updated_at FROM system_status")
        rows = cur.fetchall()
    return {r["key"]: {"value": r["value"], "updated_at": r["updated_at"]} for r in rows}

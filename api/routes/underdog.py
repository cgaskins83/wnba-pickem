from fastapi import APIRouter, HTTPException, Query, BackgroundTasks
from pydantic import BaseModel
from db import get_conn

router = APIRouter()


@router.get("/underdog/edges")
def get_edges(
    tier: str = Query(None),
    stat_type: str = Query(None),
    limit: int = Query(50, le=200),
):
    with get_conn() as conn:
        cur = conn.cursor()
        conditions = [
            "ue.tier != 'NONE'",
            # Include games that are 'today' in US time: UTC midnight through 7 AM UTC next day
            # (covers games up to ~3 AM ET / midnight PT — no WNBA game starts later)
            "ue.game_time >= date('now') || 'T00:00:00'",
            "ue.game_time <  date('now', '+1 day') || 'T07:00:00'",
        ]
        params = []

        if tier:
            conditions.append("ue.tier = ?")
            params.append(tier.upper())
        if stat_type:
            conditions.append("ue.stat_type = ?")
            params.append(stat_type.upper())

        where = " AND ".join(conditions)
        params.append(limit)

        cur.execute(f"""
            SELECT ue.id, ue.player_id, ue.stat_type, ue.line_score, ue.model_prob,
                   ue.edge_pct, ue.tier, ue.model_direction, ue.game_time,
                   ue.created_at,
                   p.name AS player_name,
                   t.abbreviation AS team_abbr,
                   opp.abbreviation AS opp_abbr
            FROM underdog_edges ue
            JOIN players p  ON p.id = ue.player_id
            JOIN teams t    ON t.id = p.team_id
            LEFT JOIN games g   ON g.id = ue.game_id
            LEFT JOIN teams opp ON opp.id = CASE
                WHEN g.home_team_id = p.team_id THEN g.away_team_id
                ELSE g.home_team_id
            END
            WHERE {where}
              AND ue.id IN (
                SELECT MAX(id) FROM underdog_edges
                GROUP BY player_id, stat_type, game_id
              )
            ORDER BY
              CASE ue.tier WHEN 'A' THEN 1 WHEN 'B' THEN 2 WHEN 'C' THEN 3 ELSE 4 END,
              ue.edge_pct DESC
            LIMIT ?
        """, params)
        rows = cur.fetchall()

    return [dict(r) for r in rows]


@router.post("/underdog/fetch")
def fetch_underdog(background_tasks: BackgroundTasks):
    from etl.underdog_client import run_underdog_fetch
    background_tasks.add_task(run_underdog_fetch)
    return {"status": "started"}


@router.post("/underdog/fetch-sync")
def fetch_underdog_sync():
    from etl.underdog_client import run_underdog_fetch
    try:
        run_underdog_fetch()
        return {"status": "complete"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class TokenUpdate(BaseModel):
    token: str


class CredentialsUpdate(BaseModel):
    email: str
    password: str


@router.post("/underdog/token")
def update_token(body: TokenUpdate):
    """Manual Bearer token fallback — used when auto-login isn't set up."""
    if not body.token:
        raise HTTPException(status_code=400, detail="Token required")

    token = body.token.strip()
    for prefix in ("authorization: bearer ", "authorization:bearer ", "bearer "):
        if token.lower().startswith(prefix):
            token = token[len(prefix):].strip()

    with get_conn() as conn:
        conn.execute("""
            INSERT INTO system_status (key, value, updated_at)
            VALUES ('underdog_token', ?, datetime('now'))
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, (token,))
        conn.execute("""
            INSERT INTO system_status (key, value, updated_at)
            VALUES ('underdog_cookie_status', 'active', datetime('now'))
            ON CONFLICT(key) DO UPDATE SET value = 'active', updated_at = excluded.updated_at
        """)
    return {"status": "saved"}


@router.post("/underdog/credentials")
def update_credentials(body: CredentialsUpdate):
    """Store email + password for auto-login on every fetch."""
    if not body.email or not body.password:
        raise HTTPException(status_code=400, detail="Email and password required")

    with get_conn() as conn:
        for key, val in [("underdog_email", body.email), ("underdog_password", body.password)]:
            conn.execute("""
                INSERT INTO system_status (key, value, updated_at)
                VALUES (?, ?, datetime('now'))
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """, (key, val))
    return {"status": "saved"}


@router.get("/underdog/cookie-status")
def cookie_status():
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT key, value FROM system_status
            WHERE key IN ('underdog_cookie_status', 'last_ud_fetch', 'underdog_email')
        """)
        raw = {r["key"]: r["value"] for r in cur.fetchall()}
    return {
        "underdog_cookie_status": raw.get("underdog_cookie_status"),
        "last_ud_fetch":          raw.get("last_ud_fetch"),
        "has_credentials":        bool(raw.get("underdog_email")),
    }

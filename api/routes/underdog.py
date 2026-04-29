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


@router.get("/underdog/debug")
def debug_fetch():
    """Diagnose why Underdog fetch produces no picks — returns step-by-step results."""
    from etl.underdog_client import login_and_get_token, fetch_lines, parse_and_store_lines, STAT_MAP
    from db import get_conn as _gc

    import httpx
    from etl.underdog_client import UD_AUTH, UD_AUD, UD_CLIENT, _get_stored

    result = {}

    # Step 1: check stored credentials
    email    = _get_stored("underdog_email")
    password = _get_stored("underdog_password")
    result["has_email"]    = bool(email)
    result["has_password"] = bool(password)

    if not email or not password:
        result["login"] = "FAILED — credentials not stored"
        return result

    # Step 2: attempt Auth0 login and show raw response
    try:
        r = httpx.post(UD_AUTH, json={
            "grant_type": "password",
            "username":   email,
            "password":   password,
            "audience":   UD_AUD,
            "client_id":  UD_CLIENT,
            "scope":      "offline_access",
        }, headers={"Content-Type": "application/json"}, timeout=15)
        result["auth_status"] = r.status_code
        result["auth_response"] = r.text[:300]
        token = r.json().get("access_token", "") if r.status_code == 200 else ""
    except Exception as e:
        result["auth_error"] = str(e)
        return result

    result["login"] = "ok" if token else "FAILED (Cloudflare blocked) — using stored token fallback"
    result["token_prefix"] = token[:12] + "..." if token else None

    # Step 2: fetch raw lines (uses stored token fallback if login failed)
    try:
        data = fetch_lines()
        result["fetch_status"] = "ok" if data else "returned empty"
        result["fetch_top_keys"] = list(data.keys()) if data else []
    except Exception as e:
        result["fetch"] = f"FAILED: {e}"
        return result

    raw_lines = data.get("over_under_lines", [])
    result["raw_lines_returned"] = len(raw_lines)
    result["top_level_keys"] = list(data.keys())

    if not raw_lines:
        result["fetch"] = "API returned 0 lines — endpoint may have changed or no WNBA lines posted yet"
        # Show a sample of what came back to help debug
        result["sample_data"] = {k: (v[:2] if isinstance(v, list) else str(v)[:200])
                                  for k, v in data.items()}
        return result

    # Step 3: show a sample raw line so we can see field names
    result["sample_line"] = raw_lines[0] if raw_lines else None

    # Step 4: check stat mapping hits
    stat_hits = {}
    for line in raw_lines:
        raw = (line.get("over_under") or line.get("stat_value") or "").lower().strip()
        mapped = STAT_MAP.get(raw, "UNMAPPED")
        stat_hits[raw] = stat_hits.get(raw, 0) + 1
    result["stat_types_seen"] = stat_hits

    # Step 5: parse without storing (count matches)
    try:
        stored = parse_and_store_lines(data)
        result["lines_stored"] = len(stored)
    except Exception as e:
        result["parse_error"] = str(e)

    # Step 6: check DB player count
    with _gc() as conn:
        n = conn.execute("SELECT COUNT(*) AS n FROM players").fetchone()["n"]
        result["db_players"] = n

    return result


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

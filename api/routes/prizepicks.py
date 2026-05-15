from fastapi import APIRouter, HTTPException, Query, BackgroundTasks
from pydantic import BaseModel
from db import get_conn

router = APIRouter()


@router.get("/prizepicks/edges")
def get_edges(
    tier: str = Query(None),
    stat_type: str = Query(None),
    odds_type: str = Query(None),
    limit: int = Query(50, le=200),
):
    with get_conn() as conn:
        cur = conn.cursor()
        conditions = [
            "pe.tier != 'NONE'",
            "pe.game_time > datetime('now', '-3 hours')",
            "pe.game_time <  date('now', '+2 days') || 'T07:00:00'",
        ]
        params = []

        if tier:
            conditions.append("pe.tier = ?")
            params.append(tier.upper())
        if stat_type:
            conditions.append("pe.stat_type = ?")
            params.append(stat_type.upper())
        if odds_type:
            conditions.append("COALESCE(pl.odds_type, 'standard') = ?")
            params.append(odds_type.lower())

        where = " AND ".join(conditions)
        params.append(limit)

        cur.execute(f"""
            SELECT pe.id, pe.player_id, pe.stat_type, pe.line_score, pe.model_prob,
                   pe.edge_pct, pe.tier, pe.model_direction, pe.game_time,
                   pe.created_at,
                   p.name AS player_name,
                   t.abbreviation AS team_abbr,
                   opp.abbreviation AS opp_abbr,
                   COALESCE(pl.odds_type, 'standard') AS odds_type,
                   pred.median_pred AS model_pred,
                   CASE WHEN pe.game_id IS NULL THEN 'partial'
                        ELSE COALESCE(pred.feature_completeness, 'full')
                   END AS feature_completeness
            FROM prizepicks_edges pe
            JOIN players p  ON p.id = pe.player_id
            JOIN teams t    ON t.id = p.team_id
            LEFT JOIN prizepicks_lines pl ON pl.id = pe.prizepicks_line_id
            LEFT JOIN games g   ON g.id = pe.game_id
            LEFT JOIN teams opp ON opp.id = CASE
                WHEN g.home_team_id = p.team_id THEN g.away_team_id
                ELSE g.home_team_id
            END
            LEFT JOIN (
                SELECT player_id, stat_type, game_id, median_pred, feature_completeness
                FROM predictions
                WHERE id IN (
                    SELECT MAX(id) FROM predictions GROUP BY player_id, stat_type, game_id
                )
            ) pred ON pred.player_id = pe.player_id
                   AND pred.stat_type = pe.stat_type
                   AND pred.game_id   = pe.game_id
            WHERE {where}
              AND pe.id IN (
                SELECT MAX(id) FROM prizepicks_edges
                GROUP BY player_id, stat_type, date(game_time)
              )
            ORDER BY
              CASE pe.tier WHEN 'A' THEN 1 WHEN 'B' THEN 2 WHEN 'C' THEN 3 ELSE 4 END,
              pe.edge_pct DESC
            LIMIT ?
        """, params)
        rows = cur.fetchall()

    return [dict(r) for r in rows]


@router.post("/prizepicks/fetch")
def fetch_prizepicks(background_tasks: BackgroundTasks):
    from etl.prizepicks_client import fetch_projections, parse_and_store_projections, compute_edges
    import logging
    log = logging.getLogger(__name__)

    log.info("Running PrizePicks fetch...")
    data = fetch_projections()
    if not data:
        return {"status": "complete", "lines_stored": 0}

    stored = parse_and_store_projections(data)
    log.info(f"PrizePicks lines committed — firing edge computation in background")
    background_tasks.add_task(compute_edges, stored)
    return {"status": "complete", "lines_stored": len(stored)}


@router.post("/prizepicks/fetch-sync")
def fetch_prizepicks_sync():
    from etl.prizepicks_client import run_prizepicks_fetch
    try:
        run_prizepicks_fetch()
        return {"status": "complete"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class CookieUpdate(BaseModel):
    cookie: str


@router.post("/prizepicks/cookie")
def update_cookie(body: CookieUpdate):
    if not body.cookie:
        raise HTTPException(status_code=400, detail="Cookie required")
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO system_status (key, value, updated_at)
            VALUES ('prizepicks_cookie', ?, datetime('now'))
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """, (body.cookie,))
        conn.execute("""
            INSERT INTO system_status (key, value, updated_at)
            VALUES ('prizepicks_cookie_status', 'active', datetime('now'))
            ON CONFLICT(key) DO UPDATE SET value = 'active', updated_at = excluded.updated_at
        """)
    return {"status": "saved"}


@router.get("/prizepicks/cookie-status")
def cookie_status():
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT key, value FROM system_status
            WHERE key IN ('prizepicks_cookie_status', 'last_pp_fetch')
        """)
        rows = {r["key"]: {"value": r["value"]} for r in cur.fetchall()}
    if "prizepicks_cookie_status" not in rows:
        rows["prizepicks_cookie_status"] = {"value": "missing"}
    return rows

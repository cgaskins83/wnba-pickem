from fastapi import APIRouter, Query
from pydantic import BaseModel
from db import get_conn

router = APIRouter()


@router.get("/tracker/results")
def pick_results(
    tier: str = Query(None),
    limit: int = Query(100, le=500),
):
    with get_conn() as conn:
        cur = conn.cursor()
        conditions = []
        params = []

        if tier:
            conditions.append("pr.tier = ?")
            params.append(tier.upper())

        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        params.append(limit)

        cur.execute(f"""
            SELECT pr.id, pr.stat_type, pr.line_score, pr.actual_stat,
                   pr.model_direction, pr.result, pr.edge_pct, pr.tier,
                   pr.clv_delta, pr.settled_at,
                   p.name AS player_name
            FROM pick_results pr
            JOIN players p ON p.id = pr.player_id
            {where}
            ORDER BY pr.settled_at DESC
            LIMIT ?
        """, params)
        rows = cur.fetchall()

    return [dict(r) for r in rows]


@router.get("/tracker/summary")
def pick_summary():
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT
                tier,
                COUNT(*) AS total,
                SUM(CASE WHEN result = 'HIT' THEN 1 ELSE 0 END) AS hits,
                ROUND(AVG(CASE WHEN result = 'HIT' THEN 1.0 ELSE 0.0 END) * 100, 1) AS hit_rate_pct,
                ROUND(AVG(edge_pct), 2) AS avg_edge,
                ROUND(AVG(clv_delta), 3) AS avg_clv
            FROM pick_results
            WHERE tier != 'NONE'
            GROUP BY tier
            ORDER BY CASE tier WHEN 'A' THEN 1 WHEN 'B' THEN 2 WHEN 'C' THEN 3 ELSE 4 END
        """)
        tiers = cur.fetchall()

        cur.execute("""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN result = 'HIT' THEN 1 ELSE 0 END) AS hits,
                ROUND(AVG(CASE WHEN result = 'HIT' THEN 1.0 ELSE 0.0 END) * 100, 1) AS hit_rate_pct,
                ROUND(AVG(edge_pct), 2) AS avg_edge,
                ROUND(AVG(clv_delta), 3) AS avg_clv
            FROM pick_results
            WHERE tier != 'NONE'
        """)
        overall = cur.fetchone()

    return {
        "overall": dict(overall) if overall else {},
        "by_tier": [dict(r) for r in tiers],
    }


@router.get("/tracker/pnl")
def pick_pnl():
    """Daily and cumulative P&L in units (1 unit staked per pick)."""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT
                date(settled_at) AS date,
                SUM(CASE WHEN result = 'HIT' THEN 1.0 ELSE -1.0 END) AS daily_units
            FROM pick_results
            WHERE tier != 'NONE' AND source IN ('live', 'live_underdog')
            GROUP BY date(settled_at)
            ORDER BY date
        """)
        rows = cur.fetchall()

    cumulative = 0.0
    result = []
    for r in rows:
        cumulative += float(r["daily_units"])
        result.append({
            "date":             r["date"],
            "daily_units":      round(float(r["daily_units"]), 2),
            "cumulative_units": round(cumulative, 2),
        })
    return result


@router.get("/tracker/health")
def model_health():
    """Win rates over rolling windows for model health monitoring."""
    with get_conn() as conn:
        cur = conn.cursor()

        def _rolling(days: int):
            # Filter by game date where available, fall back to settled_at.
            # game_id can be NULL for older live picks (added via migration),
            # so LEFT JOIN — otherwise the INNER JOIN silently drops all rows
            # with no game_id and the window comes back empty.
            modifier = f"-{days} days"
            cur.execute("""
                SELECT
                    pr.tier,
                    COUNT(*) AS total,
                    ROUND(AVG(CASE WHEN pr.result = 'HIT' THEN 1.0 ELSE 0.0 END) * 100, 1) AS win_rate
                FROM pick_results pr
                LEFT JOIN games g ON g.id = pr.game_id
                WHERE pr.tier != 'NONE'
                  AND pr.source IN ('live', 'live_underdog')
                  AND date(COALESCE(g.game_time, pr.settled_at)) >= date('now', ?)
                GROUP BY pr.tier
                ORDER BY CASE pr.tier WHEN 'A' THEN 1 WHEN 'B' THEN 2 WHEN 'C' THEN 3 ELSE 4 END
            """, (modifier,))
            return [dict(r) for r in cur.fetchall()]

        rolling_7d  = _rolling(7)
        rolling_30d = _rolling(30)

        # Elite (A-tier) last 20 picks alert — order by game date, fall back to settled_at
        cur.execute("""
            SELECT ROUND(AVG(CASE WHEN pr.result = 'HIT' THEN 1.0 ELSE 0.0 END) * 100, 1) AS rate
            FROM (
                SELECT pr.result FROM pick_results pr
                LEFT JOIN games g ON g.id = pr.game_id
                WHERE pr.tier = 'A' AND pr.source IN ('live', 'live_underdog')
                ORDER BY COALESCE(g.game_time, pr.settled_at) DESC LIMIT 20
            )
        """)
        elite_row  = cur.fetchone()
        elite_rate = float(elite_row["rate"] or 0) if elite_row else 0.0

    return {
        "elite_alert":        elite_rate < 55 and elite_rate > 0,
        "elite_20pick_rate":  elite_rate,
        "rolling_7d":         rolling_7d,
        "rolling_30d":        rolling_30d,
    }


@router.get("/tracker/calibration")
def tracker_calibration():
    """Probability bucket calibration: when model says X%, what actually hit?"""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT
                ROUND(CASE WHEN model_direction = 'OVER'
                           THEN model_prob
                           ELSE 1.0 - model_prob
                      END * 10) / 10 AS prob_bucket,
                ROUND(AVG(CASE WHEN result = 'HIT' THEN 1.0 ELSE 0.0 END), 4) AS actual_hit_rate,
                COUNT(*) AS sample_size
            FROM pick_results
            WHERE model_prob IS NOT NULL AND tier != 'NONE'
            GROUP BY prob_bucket
            HAVING COUNT(*) >= 5
            ORDER BY prob_bucket
        """)
        rows = cur.fetchall()
    return [dict(r) for r in rows]


@router.get("/tracker/manual-picks")
def manual_picks():
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT mp.id, mp.stat_type, mp.line_score, mp.direction,
                   mp.platform, mp.stake, mp.payout_mult,
                   mp.pick_date, mp.actual_stat, mp.result, mp.notes,
                   p.name AS player_name
            FROM manual_picks mp
            LEFT JOIN players p ON p.id = mp.player_id
            ORDER BY mp.pick_date DESC, mp.created_at DESC
        """)
        rows = cur.fetchall()
    return [dict(r) for r in rows]


class ManualPickIn(BaseModel):
    player_name: str
    stat_type: str
    line_score: float
    direction: str
    platform: str = "prizepicks"
    stake: float = 10.0
    payout_mult: float = 2.0
    pick_date: str
    notes: str = ""


class ManualPickResult(BaseModel):
    result: str          # HIT or MISS
    actual_stat: float = None


@router.post("/tracker/manual-picks")
def add_manual_pick(body: ManualPickIn):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT id FROM players WHERE name LIKE ? ORDER BY id LIMIT 1",
            (f"%{body.player_name}%",)
        )
        row = cur.fetchone()
        player_id = row["id"] if row else None

        cur = conn.execute("""
            INSERT INTO manual_picks
              (player_id, stat_type, line_score, direction, platform,
               stake, payout_mult, pick_date, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (player_id, body.stat_type.upper(), body.line_score,
              body.direction.upper(), body.platform,
              body.stake, body.payout_mult, body.pick_date, body.notes))
    return {"id": cur.lastrowid, "status": "saved"}


@router.patch("/tracker/manual-picks/{pick_id}")
def settle_manual_pick(pick_id: int, body: ManualPickResult):
    if body.result not in ("HIT", "MISS"):
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail="result must be HIT or MISS")
    with get_conn() as conn:
        conn.execute("""
            UPDATE manual_picks SET result = ?, actual_stat = ?
            WHERE id = ?
        """, (body.result, body.actual_stat, pick_id))
    return {"status": "updated"}


@router.get("/tracker/clv")
def clv_report(limit: int = Query(50, le=200)):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT pr.stat_type, pr.line_score, pr.clv_delta,
                   pr.model_direction, pr.result, pr.tier, pr.settled_at,
                   p.name AS player_name
            FROM pick_results pr
            JOIN players p ON p.id = pr.player_id
            WHERE pr.clv_delta IS NOT NULL
            ORDER BY ABS(pr.clv_delta) DESC
            LIMIT ?
        """, (limit,))
        rows = cur.fetchall()

    return [dict(r) for r in rows]

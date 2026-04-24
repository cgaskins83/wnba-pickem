from fastapi import APIRouter, Query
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

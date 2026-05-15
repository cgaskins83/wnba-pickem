from datetime import datetime
from collections import defaultdict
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


@router.get("/reliability")
def get_reliability_diagram():
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT
                sp.suppression_reason,
                sp.prob_over,
                CASE sp.stat_type
                    WHEN 'PTS' THEN pl.points
                    WHEN 'REB' THEN pl.rebounds
                    WHEN 'AST' THEN pl.assists
                    WHEN 'STL' THEN pl.steals
                    WHEN 'BLK' THEN pl.blocks
                    WHEN '3PM' THEN pl.threes_made
                    WHEN 'PRA' THEN pl.pra
                    WHEN 'PR'  THEN pl.pr
                    WHEN 'PA'  THEN pl.pa
                END AS actual,
                sp.line_score
            FROM suppressed_picks sp
            JOIN games g ON g.id = sp.game_id AND g.status = 'final'
            JOIN player_logs pl
                ON pl.player_id = sp.player_id
                AND pl.game_id = sp.game_id
            WHERE sp.prob_over IS NOT NULL
        """)
        rows = cur.fetchall()

    strata = defaultdict(list)
    for row in rows:
        if row["actual"] is not None:
            went_over = 1 if row["actual"] > row["line_score"] else 0
            strata[row["suppression_reason"]].append(
                (row["prob_over"], went_over)
            )

    n_bins = 10
    result = {}
    for reason, pairs in strata.items():
        bins = [[] for _ in range(n_bins)]
        for prob, outcome in pairs:
            idx = min(int(prob * n_bins), n_bins - 1)
            bins[idx].append(outcome)
        result[reason] = {
            "n": len(pairs),
            "bins": [
                {
                    "prob_over_min":    round(i / n_bins, 1),
                    "prob_over_max":    round((i + 1) / n_bins, 1),
                    "n":                len(b),
                    "actual_over_rate": round(sum(b) / len(b), 4) if b else None,
                }
                for i, b in enumerate(bins)
            ],
        }

    return {
        "generated_at": datetime.utcnow().isoformat(),
        "strata": result,
    }

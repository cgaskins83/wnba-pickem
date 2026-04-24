"""
Model calibration endpoint.

Compares predicted probability (model_prob) against observed hit rate in
settled picks, grouped by confidence tier and edge bucket.

Bayesian shrinkage prevents small-sample buckets from appearing artificially
over- or under-confident:

    shrunk_rate = (n * raw_rate + k * 0.5) / (n + k)

where k=20 (prior weight equivalent to 20 pseudo-observations at 50%).
A tier with n=5 and 4 hits would raw to 80% but shrinks to 60.0%.
A tier with n=200 and 160 hits would raw and shrink both land near 80%.
"""
from fastapi import APIRouter
from db import get_conn

router = APIRouter()

_PRIOR_K = 20          # Bayesian prior weight — 20 pseudo-observations at 0.5
_TIER_ORDER = {"A": 1, "B": 2, "C": 3, "NONE": 4}


def _shrink(n: int, hits: int) -> float:
    """Apply Bayesian shrinkage toward 0.5."""
    if n == 0:
        return 0.5
    raw = hits / n
    return round((_PRIOR_K * 0.5 + n * raw) / (_PRIOR_K + n), 4)


@router.get("/calibration")
def calibration_summary():
    """
    Calibration by tier and stat type.
    Returns raw hit rate, Bayesian-shrunk rate, and model's average predicted
    probability for each group.
    """
    with get_conn() as conn:
        cur = conn.cursor()

        # ── By tier ────────────────────────────────────────────────
        cur.execute("""
            SELECT
                pr.tier,
                COUNT(*) AS total,
                SUM(CASE WHEN pr.result = 'HIT' THEN 1 ELSE 0 END) AS hits,
                AVG(pe.model_prob) AS avg_model_prob
            FROM pick_results pr
            LEFT JOIN prizepicks_edges pe ON pe.id = pr.edge_id
            WHERE pr.tier != 'NONE'
            GROUP BY pr.tier
        """)
        tier_rows = cur.fetchall()

        # ── By stat type ───────────────────────────────────────────
        cur.execute("""
            SELECT
                pr.stat_type,
                COUNT(*) AS total,
                SUM(CASE WHEN pr.result = 'HIT' THEN 1 ELSE 0 END) AS hits,
                AVG(pe.model_prob) AS avg_model_prob
            FROM pick_results pr
            LEFT JOIN prizepicks_edges pe ON pe.id = pr.edge_id
            WHERE pr.tier != 'NONE'
            GROUP BY pr.stat_type
            ORDER BY pr.stat_type
        """)
        stat_rows = cur.fetchall()

    def _fmt_tier(r) -> dict:
        n    = r["total"] or 0
        hits = r["hits"]  or 0
        raw  = round(hits / n, 4) if n > 0 else None
        shrunk = _shrink(n, hits)
        avg_prob = round(float(r["avg_model_prob"]), 4) if r["avg_model_prob"] else None
        gap = round(shrunk - avg_prob, 4) if avg_prob is not None else None
        return {
            "tier":            r["tier"],
            "total":           n,
            "hits":            hits,
            "raw_hit_rate":    raw,
            "shrunk_hit_rate": shrunk,
            "model_avg_prob":  avg_prob,
            "calibration_gap": gap,   # positive = model under-confident, negative = over-confident
        }

    def _fmt_stat(r) -> dict:
        n    = r["total"] or 0
        hits = r["hits"]  or 0
        raw  = round(hits / n, 4) if n > 0 else None
        return {
            "stat_type":       r["stat_type"],
            "total":           n,
            "hits":            hits,
            "raw_hit_rate":    raw,
            "shrunk_hit_rate": _shrink(n, hits),
            "model_avg_prob":  round(float(r["avg_model_prob"]), 4) if r["avg_model_prob"] else None,
        }

    return {
        "by_tier": sorted(
            [_fmt_tier(r) for r in tier_rows],
            key=lambda x: _TIER_ORDER.get(x["tier"], 99),
        ),
        "by_stat": [_fmt_stat(r) for r in stat_rows],
        "prior_weight": _PRIOR_K,
        "note": "calibration_gap > 0 means model under-confident; < 0 means over-confident",
    }


@router.get("/calibration/buckets")
def calibration_buckets():
    """
    Detailed calibration breakdown by 5-point edge buckets.
    Shows whether the model is well-calibrated across the full edge range.
    """
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT
                pr.tier,
                pr.stat_type,
                CAST(ROUND(pr.edge_pct / 5.0) * 5 AS INTEGER) AS edge_bucket,
                COUNT(*) AS total,
                SUM(CASE WHEN pr.result = 'HIT' THEN 1 ELSE 0 END) AS hits,
                AVG(pe.model_prob) AS avg_model_prob
            FROM pick_results pr
            LEFT JOIN prizepicks_edges pe ON pe.id = pr.edge_id
            WHERE pr.tier != 'NONE' AND pr.edge_pct IS NOT NULL
            GROUP BY pr.tier, pr.stat_type, edge_bucket
            ORDER BY pr.stat_type, edge_bucket
        """)
        rows = cur.fetchall()

    result = []
    for r in rows:
        n    = r["total"] or 0
        hits = r["hits"]  or 0
        result.append({
            "tier":            r["tier"],
            "stat_type":       r["stat_type"],
            "edge_bucket_pct": r["edge_bucket"],
            "total":           n,
            "hits":            hits,
            "raw_hit_rate":    round(hits / n, 4) if n > 0 else None,
            "shrunk_hit_rate": _shrink(n, hits),
            "model_avg_prob":  round(float(r["avg_model_prob"]), 4) if r["avg_model_prob"] else None,
        })

    return result

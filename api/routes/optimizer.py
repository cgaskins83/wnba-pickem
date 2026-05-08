"""
Slate optimizer — picks the highest-EV multi-leg PrizePicks combinations.

Strategy:
  - Only considers edge tier A/B/C predictions for today's slate
  - Builds all combinations of size `legs` (default 2–5)
  - Scores each combo by combined EV = sum of per-leg EV
  - Correlation filter: skips combos where >1 leg is on the same team
    (same-team props are correlated — a team blowout lifts all simultaneously)
  - Returns top `limit` combos sorted by combined EV descending

POST /api/predictions/optimize
{
  "legs": 3,          // legs per combo (2–6, default 3)
  "min_tier": "B",    // minimum tier to include ("A", "B", or "C")
  "limit": 10,        // top N combos to return (max 25)
  "same_team_max": 1  // max legs from one team per combo (default 1)
}
"""
from itertools import combinations
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from db import get_conn

router = APIRouter()

_TIER_RANK = {"A": 1, "B": 2, "C": 3, "NONE": 4}


class OptimizeRequest(BaseModel):
    legs:          int                       = Field(3, ge=2, le=6)
    min_tier:      Literal["A", "B", "C"]   = "B"
    limit:         int                       = Field(10, ge=1, le=25)
    same_team_max: int                       = Field(1, ge=1, le=6)


@router.post("/predictions/optimize")
def optimize_slate(req: OptimizeRequest):
    """
    Return top multi-leg PrizePicks combinations for today's slate,
    ranked by combined EV with a same-team correlation cap.
    """
    min_rank = _TIER_RANK[req.min_tier]

    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT
                pe.id,
                pe.player_id,
                pe.stat_type,
                pe.line_score,
                pe.model_prob,
                pe.edge_pct,
                pe.tier,
                pe.model_direction,
                p.name        AS player_name,
                p.team_id,
                t.abbreviation AS team_abbr,
                pe.game_time
            FROM prizepicks_edges pe
            JOIN players p ON p.id = pe.player_id
            JOIN teams   t ON t.id = p.team_id
            WHERE date(pe.game_time) = date('now')
              AND pe.tier != 'NONE'
            ORDER BY pe.edge_pct DESC
        """)
        rows = cur.fetchall()

    # Filter by min_tier
    candidates = [
        dict(r) for r in rows
        if _TIER_RANK.get(r["tier"], 99) <= min_rank
    ]

    if len(candidates) < req.legs:
        return {
            "combos": [],
            "message": f"Only {len(candidates)} eligible legs — need at least {req.legs}",
        }

    # Pre-compute per-leg EV: eff_prob * 2 - 1 (standard pick'em payout)
    for c in candidates:
        prob = float(c["model_prob"])
        eff  = prob if c["model_direction"] == "OVER" else (1 - prob)
        c["leg_ev"] = round(eff * 2 - 1, 4)

    best_combos = []

    PAYOUT = {2: 3, 3: 5, 4: 10, 5: 20, 6: 25}
    payout = PAYOUT.get(req.legs, 5)
    KELLY_FRAC = 0.25

    from collections import Counter
    for combo in combinations(candidates, req.legs):
        # Same-team correlation cap
        team_counts = Counter(leg["team_id"] for leg in combo)
        if max(team_counts.values()) > req.same_team_max:
            continue

        combined_prob = 1.0
        for leg in combo:
            prob = float(leg["model_prob"])
            eff  = prob if leg["model_direction"] == "OVER" else (1 - prob)
            combined_prob *= eff

        # True parlay EV: E[return] - 1
        combined_ev    = round(combined_prob * payout - 1, 4)
        kelly_fraction = max(0.0, (combined_prob * payout - 1) / (payout - 1))
        kelly_stake    = round(kelly_fraction * KELLY_FRAC, 4)  # as fraction of bankroll

        best_combos.append({
            "combined_prob": round(combined_prob, 4),
            "combined_ev":   combined_ev,
            "kelly_stake":   kelly_stake,
            "payout":        payout,
            "legs": [
                {
                    "player_name":    leg["player_name"],
                    "team_abbr":      leg["team_abbr"],
                    "stat_type":      leg["stat_type"],
                    "line_score":     leg["line_score"],
                    "direction":      leg["model_direction"],
                    "tier":           leg["tier"],
                    "edge_pct":       leg["edge_pct"],
                    "model_prob":     round(float(leg["model_prob"]), 4),
                    "leg_ev":         leg["leg_ev"],
                    "game_time":      leg["game_time"],
                }
                for leg in combo
            ],
        })

    best_combos.sort(key=lambda x: x["combined_ev"], reverse=True)

    return {
        "combos":        best_combos[: req.limit],
        "total_checked": len(best_combos),
        "eligible_legs": len(candidates),
    }

"""
Slate bet-logging routes.

A "slate" is a grouped multi-leg bet (e.g. 3-leg power play on PrizePicks).
Each slate contains one or more slate_picks.  Results are auto-settled nightly
by results_reconciler.py; this file provides the CRUD surface for logging and
reporting.

Endpoints
---------
POST   /api/slates                       Create a new slate
POST   /api/slates/{slate_id}/picks      Add a pick to a slate
GET    /api/slates                       List slates (optional ?date=YYYY-MM-DD)
GET    /api/slates/weekly                Weekly P&L report
PATCH  /api/slates/{slate_id}            Update payout_mult or result manually
"""

from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, field_validator
from db import get_conn

router = APIRouter()

VALID_DIRECTIONS = {"OVER", "UNDER"}
VALID_RESULTS    = {"win", "loss", "pending"}
VALID_PLATFORMS  = {"prizepicks", "underdog", "other"}

# ── Pydantic models ────────────────────────────────────────────────────────────

class SlateCreate(BaseModel):
    name: str
    platform: str = "prizepicks"
    date: str           # YYYY-MM-DD
    payout_mult: float = 3.0

    @field_validator("platform")
    @classmethod
    def validate_platform(cls, v: str) -> str:
        v = v.lower()
        if v not in VALID_PLATFORMS:
            raise ValueError(f"platform must be one of {VALID_PLATFORMS}")
        return v

    @field_validator("date")
    @classmethod
    def validate_date(cls, v: str) -> str:
        # Ensure parseable ISO date
        date.fromisoformat(v)
        return v

    @field_validator("payout_mult")
    @classmethod
    def validate_payout_mult(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("payout_mult must be positive")
        return v


class SlatePickCreate(BaseModel):
    player_id: int
    game_id: Optional[int] = None
    stat_type: str
    line_score: float
    direction: str
    stake: float
    prediction_id: Optional[int] = None

    @field_validator("direction")
    @classmethod
    def validate_direction(cls, v: str) -> str:
        v = v.upper()
        if v not in VALID_DIRECTIONS:
            raise ValueError(f"direction must be OVER or UNDER")
        return v

    @field_validator("stat_type")
    @classmethod
    def normalize_stat_type(cls, v: str) -> str:
        return v.upper()

    @field_validator("stake")
    @classmethod
    def validate_stake(cls, v: float) -> float:
        if v < 0:
            raise ValueError("stake cannot be negative")
        return v


class SlatePatch(BaseModel):
    payout_mult: Optional[float] = None
    result: Optional[str] = None

    @field_validator("result")
    @classmethod
    def validate_result(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in VALID_RESULTS:
            raise ValueError(f"result must be one of {VALID_RESULTS}")
        return v

    @field_validator("payout_mult")
    @classmethod
    def validate_payout_mult(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and v <= 0:
            raise ValueError("payout_mult must be positive")
        return v


# ── Helpers ────────────────────────────────────────────────────────────────────

def _fetch_slate_with_picks(conn, slate_id: int) -> Optional[dict]:
    """Return a slate dict with its picks list, or None if not found."""
    row = conn.execute(
        "SELECT * FROM slates WHERE id = ?", (slate_id,)
    ).fetchone()
    if row is None:
        return None

    slate = dict(row)

    picks = conn.execute("""
        SELECT sp.*, p.name AS player_name, p.position,
               t.abbreviation AS team_abbr
        FROM slate_picks sp
        LEFT JOIN players p ON p.id = sp.player_id
        LEFT JOIN teams t   ON t.id = p.team_id
        WHERE sp.slate_id = ?
        ORDER BY sp.created_at
    """, (slate_id,)).fetchall()

    slate["picks"] = [dict(pk) for pk in picks]
    slate["pick_count"] = len(slate["picks"])
    return slate


def _recompute_stake_total(conn, slate_id: int) -> float:
    """Sum stake across all picks for a slate and update slates.stake_total."""
    row = conn.execute(
        "SELECT COALESCE(SUM(stake), 0.0) AS total FROM slate_picks WHERE slate_id = ?",
        (slate_id,)
    ).fetchone()
    total = float(row["total"])
    conn.execute(
        "UPDATE slates SET stake_total = ? WHERE id = ?",
        (total, slate_id)
    )
    return total


# ── POST /api/slates ───────────────────────────────────────────────────────────

@router.post("/slates", status_code=201)
def create_slate(body: SlateCreate):
    with get_conn() as conn:
        cur = conn.execute("""
            INSERT INTO slates (name, platform, date, payout_mult)
            VALUES (?, ?, ?, ?)
        """, (body.name, body.platform, body.date, body.payout_mult))
        slate_id = cur.lastrowid
        slate = _fetch_slate_with_picks(conn, slate_id)
    return slate


# ── POST /api/slates/{slate_id}/picks ─────────────────────────────────────────

@router.post("/slates/{slate_id}/picks", status_code=201)
def add_pick_to_slate(slate_id: int, body: SlatePickCreate):
    with get_conn() as conn:
        # Verify the slate exists
        slate_row = conn.execute(
            "SELECT id, result FROM slates WHERE id = ?", (slate_id,)
        ).fetchone()
        if slate_row is None:
            raise HTTPException(status_code=404, detail="Slate not found")
        if slate_row["result"] != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"Cannot add picks to a slate that is already '{slate_row['result']}'"
            )

        # Verify player exists
        player_row = conn.execute(
            "SELECT id FROM players WHERE id = ?", (body.player_id,)
        ).fetchone()
        if player_row is None:
            raise HTTPException(status_code=404, detail=f"Player {body.player_id} not found")

        # Verify game exists (if provided)
        if body.game_id is not None:
            game_row = conn.execute(
                "SELECT id FROM games WHERE id = ?", (body.game_id,)
            ).fetchone()
            if game_row is None:
                raise HTTPException(status_code=404, detail=f"Game {body.game_id} not found")

        # Verify prediction exists (if provided)
        if body.prediction_id is not None:
            pred_row = conn.execute(
                "SELECT id FROM predictions WHERE id = ?", (body.prediction_id,)
            ).fetchone()
            if pred_row is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Prediction {body.prediction_id} not found"
                )

        cur = conn.execute("""
            INSERT INTO slate_picks
              (slate_id, player_id, game_id, stat_type, line_score,
               direction, stake, prediction_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            slate_id, body.player_id, body.game_id, body.stat_type,
            body.line_score, body.direction, body.stake, body.prediction_id,
        ))
        pick_id = cur.lastrowid

        # Keep stake_total in sync
        _recompute_stake_total(conn, slate_id)

        pick = conn.execute("""
            SELECT sp.*, p.name AS player_name, p.position,
                   t.abbreviation AS team_abbr
            FROM slate_picks sp
            LEFT JOIN players p ON p.id = sp.player_id
            LEFT JOIN teams t   ON t.id = p.team_id
            WHERE sp.id = ?
        """, (pick_id,)).fetchone()

    return dict(pick)


# ── GET /api/slates ────────────────────────────────────────────────────────────

@router.get("/slates")
def list_slates(
    date_filter: Optional[str] = Query(None, alias="date"),
    platform: Optional[str] = Query(None),
    limit: int = Query(50, le=200),
):
    conditions = []
    params: list = []

    if date_filter:
        # Validate the date string
        try:
            date.fromisoformat(date_filter)
        except ValueError:
            raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")
        conditions.append("s.date = ?")
        params.append(date_filter)

    if platform:
        conditions.append("s.platform = ?")
        params.append(platform.lower())

    where_clause = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    params.append(limit)

    with get_conn() as conn:
        rows = conn.execute(f"""
            SELECT s.*,
                   COUNT(sp.id)                                      AS pick_count,
                   COALESCE(SUM(CASE WHEN sp.result='hit'  THEN 1 ELSE 0 END), 0) AS picks_hit,
                   COALESCE(SUM(CASE WHEN sp.result='miss' THEN 1 ELSE 0 END), 0) AS picks_missed,
                   COALESCE(SUM(CASE WHEN sp.result='pending' THEN 1 ELSE 0 END), 0) AS picks_pending
            FROM slates s
            LEFT JOIN slate_picks sp ON sp.slate_id = s.id
            {where_clause}
            GROUP BY s.id
            ORDER BY s.date DESC, s.created_at DESC
            LIMIT ?
        """, params).fetchall()

        slates = [dict(r) for r in rows]

        # Attach picks to each slate in one query
        if slates:
            slate_ids = [s["id"] for s in slates]
            placeholders = ",".join("?" * len(slate_ids))
            pick_rows = conn.execute(f"""
                SELECT sp.*, p.name AS player_name, p.position,
                       t.abbreviation AS team_abbr
                FROM slate_picks sp
                LEFT JOIN players p ON p.id = sp.player_id
                LEFT JOIN teams t   ON t.id = p.team_id
                WHERE sp.slate_id IN ({placeholders})
                ORDER BY sp.created_at
            """, slate_ids).fetchall()

            picks_by_slate: dict = {s["id"]: [] for s in slates}
            for pk in pick_rows:
                picks_by_slate[pk["slate_id"]].append(dict(pk))
            for s in slates:
                s["picks"] = picks_by_slate[s["id"]]

    return slates


# ── GET /api/slates/weekly ─────────────────────────────────────────────────────

@router.get("/slates/weekly")
def weekly_pnl(
    week_start: Optional[str] = Query(None, description="ISO date YYYY-MM-DD; defaults to Monday of current week"),
):
    if week_start:
        try:
            start_date = date.fromisoformat(week_start)
        except ValueError:
            raise HTTPException(status_code=400, detail="week_start must be YYYY-MM-DD")
    else:
        today = date.today()
        start_date = today - timedelta(days=today.weekday())  # Monday

    end_date = start_date + timedelta(days=6)  # Sunday

    with get_conn() as conn:
        # Aggregate at slate level, grouped by day
        day_rows = conn.execute("""
            SELECT s.date,
                   COUNT(s.id)                                      AS slate_count,
                   COALESCE(SUM(s.stake_total), 0.0)                AS total_staked,
                   COALESCE(SUM(s.payout), 0.0)                     AS total_returned,
                   COALESCE(SUM(CASE WHEN s.result='win'  THEN 1 ELSE 0 END), 0) AS wins,
                   COALESCE(SUM(CASE WHEN s.result='loss' THEN 1 ELSE 0 END), 0) AS losses,
                   COALESCE(SUM(CASE WHEN s.result='pending' THEN 1 ELSE 0 END), 0) AS pending
            FROM slates s
            WHERE s.date BETWEEN ? AND ?
            GROUP BY s.date
            ORDER BY s.date
        """, (start_date.isoformat(), end_date.isoformat())).fetchall()

        # Overall pick hit-rate for the week (across all picks in settled slates)
        hit_row = conn.execute("""
            SELECT
                COUNT(*)                                           AS total_picks,
                COALESCE(SUM(CASE WHEN sp.result='hit'  THEN 1 ELSE 0 END), 0) AS hits,
                COALESCE(SUM(CASE WHEN sp.result='miss' THEN 1 ELSE 0 END), 0) AS misses
            FROM slate_picks sp
            JOIN slates s ON s.id = sp.slate_id
            WHERE s.date BETWEEN ? AND ?
              AND sp.result != 'pending'
        """, (start_date.isoformat(), end_date.isoformat())).fetchone()

        # Weekly totals
        totals_row = conn.execute("""
            SELECT
                COALESCE(SUM(stake_total), 0.0) AS total_staked,
                COALESCE(SUM(payout), 0.0)      AS total_returned,
                COALESCE(SUM(CASE WHEN result='win'  THEN 1 ELSE 0 END), 0) AS wins,
                COALESCE(SUM(CASE WHEN result='loss' THEN 1 ELSE 0 END), 0) AS losses,
                COALESCE(SUM(CASE WHEN result='pending' THEN 1 ELSE 0 END), 0) AS pending
            FROM slates
            WHERE date BETWEEN ? AND ?
        """, (start_date.isoformat(), end_date.isoformat())).fetchone()

    total_staked   = float(totals_row["total_staked"])
    total_returned = float(totals_row["total_returned"])
    net_profit     = total_returned - total_staked
    roi_pct        = round((net_profit / total_staked * 100), 2) if total_staked > 0 else 0.0

    total_picks  = int(hit_row["total_picks"])
    total_hits   = int(hit_row["hits"])
    hit_rate_pct = round((total_hits / total_picks * 100), 2) if total_picks > 0 else 0.0

    return {
        "week_start": start_date.isoformat(),
        "week_end":   end_date.isoformat(),
        "summary": {
            "total_staked":   total_staked,
            "total_returned": total_returned,
            "net_profit":     round(net_profit, 2),
            "roi_pct":        roi_pct,
            "slate_wins":     int(totals_row["wins"]),
            "slate_losses":   int(totals_row["losses"]),
            "slates_pending": int(totals_row["pending"]),
            "pick_hit_rate_pct": hit_rate_pct,
            "total_picks_settled": total_picks,
        },
        "by_day": [dict(r) for r in day_rows],
    }


# ── PATCH /api/slates/{slate_id} ──────────────────────────────────────────────

@router.patch("/slates/{slate_id}")
def update_slate(slate_id: int, body: SlatePatch):
    if body.payout_mult is None and body.result is None:
        raise HTTPException(status_code=400, detail="Provide at least one field to update")

    with get_conn() as conn:
        slate_row = conn.execute(
            "SELECT id, stake_total, payout_mult, result FROM slates WHERE id = ?",
            (slate_id,)
        ).fetchone()
        if slate_row is None:
            raise HTTPException(status_code=404, detail="Slate not found")

        new_payout_mult = body.payout_mult if body.payout_mult is not None else slate_row["payout_mult"]
        new_result      = body.result      if body.result      is not None else slate_row["result"]

        # Recompute payout when result or payout_mult changes
        stake_total = float(slate_row["stake_total"])
        new_payout  = round(stake_total * new_payout_mult, 2) if new_result == "win" else 0.0

        conn.execute("""
            UPDATE slates
               SET payout_mult = ?,
                   result      = ?,
                   payout      = ?
             WHERE id = ?
        """, (new_payout_mult, new_result, new_payout, slate_id))

        slate = _fetch_slate_with_picks(conn, slate_id)

    return slate

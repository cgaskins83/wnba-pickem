from fastapi import APIRouter, HTTPException, Query
from db import get_conn

router = APIRouter()

SORT_COL_MAP = {
    "name":    "p.name",
    "team_id": "p.team_id",
    "position": "p.position",
}


@router.get("/players")
def list_players(
    team_id: int = Query(None),
    search: str = Query(None),
    sort: str = Query("name"),
):
    sort_col = SORT_COL_MAP.get(sort, "p.name")

    with get_conn() as conn:
        cur = conn.cursor()

        conditions = ["p.status = 'ACTIVE'"]
        params = []

        if team_id:
            conditions.append("p.team_id = ?")
            params.append(team_id)

        if search:
            conditions.append("p.name LIKE ?")
            params.append(f"%{search}%")

        where = " AND ".join(conditions)
        cur.execute(f"""
            SELECT p.id, p.name, p.position, p.jersey_number,
                   t.name AS team_name, t.abbreviation AS team_abbr
            FROM players p
            LEFT JOIN teams t ON t.id = p.team_id
            WHERE {where}
            ORDER BY {sort_col}
        """, params)
        rows = cur.fetchall()

    return [dict(r) for r in rows]


@router.get("/players/{player_id}")
def get_player(player_id: int):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT p.id, p.name, p.position, p.jersey_number,
                   t.name AS team_name, t.abbreviation AS team_abbr
            FROM players p
            LEFT JOIN teams t ON t.id = p.team_id
            WHERE p.id = ?
        """, (player_id,))
        row = cur.fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Player not found")
    return dict(row)


@router.get("/players/{player_id}/logs")
def player_logs(player_id: int, limit: int = Query(20, le=100)):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT pl.*, g.game_time,
                   ht.abbreviation AS home_abbr,
                   at2.abbreviation AS away_abbr
            FROM player_logs pl
            JOIN games g ON g.id = pl.game_id
            JOIN teams ht ON ht.id = g.home_team_id
            JOIN teams at2 ON at2.id = g.away_team_id
            WHERE pl.player_id = ?
              AND pl.exclude_injury_out = 0
            ORDER BY g.game_time DESC
            LIMIT ?
        """, (player_id, limit))
        rows = cur.fetchall()

    return [dict(r) for r in rows]


@router.get("/players/{player_id}/rolling")
def player_rolling(player_id: int):
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT stat_type, l3_avg, l5_avg, l10_avg, season_avg,
                   season_std, home_avg, away_avg, hit_rate_at_line,
                   line_used, games_played, as_of_date
            FROM player_rolling_stats
            WHERE player_id = ?
            ORDER BY as_of_date DESC, stat_type
        """, (player_id,))
        rows = cur.fetchall()

    # Latest per stat
    seen = set()
    result = []
    for r in rows:
        if r["stat_type"] not in seen:
            seen.add(r["stat_type"])
            result.append(dict(r))
    return result

"""
Compute team defensive ratings from player_logs — SQLite version.
No external API needed.

Strategy:
  1. Try current-season logs first (last 200 opponent logs, season-filtered).
  2. If a team has < 50 rows (early season, e.g. Day 1-14), fall back to
     the last 200 logs across ALL seasons. This prevents garbage rankings
     on Opening Day when only 2-4 games have been played — sharp books
     don't reset their defensive models on Day 1 either.
  3. Rank all teams 1=stingiest per stat and write rank columns.
"""
import logging
from datetime import date
from db import get_conn

logger = logging.getLogger(__name__)

# Minimum current-season rows before trusting season-only data.
# With ~12 players × 10+ mins × N games, 50 rows ≈ 4-5 team games played.
_MIN_SEASON_ROWS = 50


def _query_logs(cur, team_id: int, as_of_str: str, season: int = None, limit: int = 200):
    """Return opponent logs for team_id up to as_of_str, optionally season-filtered."""
    params = [team_id, as_of_str]
    season_filter = ""
    if season:
        season_filter = "AND g.season = ?"
        params.append(season)
    params.append(limit)

    cur.execute(f"""
        SELECT pl.points, pl.rebounds, pl.assists, pl.threes_made,
               pl.steals, pl.blocks
        FROM player_logs pl
        JOIN games g ON g.id = pl.game_id
        WHERE pl.opponent_id = ?
          AND pl.exclude_blowout = 0
          AND pl.exclude_injury_out = 0
          AND pl.minutes >= 10
          AND date(g.game_time) <= ?
          {season_filter}
        ORDER BY g.game_time DESC
        LIMIT ?
    """, params)
    return cur.fetchall()


def compute_defense_ratings(season: int = None, as_of: date = None):
    if as_of is None:
        as_of = date.today()
    as_of_str  = as_of.isoformat()
    season_val = season or 2025

    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id FROM teams")
        teams = [r["id"] for r in cur.fetchall()]

        team_avgs = {}  # team_id → {pts, reb, ast, pm3, stl, blk}
        early_season_fallbacks = 0

        for team_id in teams:
            rows = _query_logs(cur, team_id, as_of_str, season=season)

            # Early-season fallback: not enough current-season data
            if len(rows) < _MIN_SEASON_ROWS and season:
                rows = _query_logs(cur, team_id, as_of_str, season=None)
                if rows:
                    early_season_fallbacks += 1

            if len(rows) < 10:
                continue

            def mean(col):
                vals = [float(r[col] or 0) for r in rows]
                return round(sum(vals) / len(vals), 3)

            team_avgs[team_id] = {
                "pts": mean("points"),
                "reb": mean("rebounds"),
                "ast": mean("assists"),
                "pm3": mean("threes_made"),
                "stl": mean("steals"),
                "blk": mean("blocks"),
            }

            conn.execute("""
                INSERT INTO team_defense_ratings
                  (team_id, season, as_of_date, drtg)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(team_id, season, as_of_date) DO UPDATE
                  SET drtg = excluded.drtg
            """, (team_id, season_val, as_of_str, team_avgs[team_id]["pts"]))

        if not team_avgs:
            logger.info("No team data available for defense ratings")
            return

        if early_season_fallbacks:
            logger.info(
                f"Early-season mode: {early_season_fallbacks} teams used prior-season "
                f"logs (< {_MIN_SEASON_ROWS} current-season rows)"
            )

        # Rank teams for each stat (1 = allows fewest = best defense)
        def rank_asc(key):
            ordered = sorted(team_avgs.items(), key=lambda x: x[1][key])
            return {tid: i + 1 for i, (tid, _) in enumerate(ordered)}

        pts_ranks = rank_asc("pts")
        reb_ranks = rank_asc("reb")
        ast_ranks = rank_asc("ast")
        pm3_ranks = rank_asc("pm3")
        stl_ranks = rank_asc("stl")
        blk_ranks = rank_asc("blk")

        for team_id in team_avgs:
            conn.execute("""
                UPDATE team_defense_ratings
                SET opp_pts_rank = ?,
                    opp_reb_rank = ?,
                    opp_ast_rank = ?,
                    opp_3pm_rank = ?,
                    opp_stl_rank = ?,
                    opp_blk_rank = ?
                WHERE team_id = ? AND season = ? AND as_of_date = ?
            """, (
                pts_ranks[team_id], reb_ranks[team_id],
                ast_ranks[team_id], pm3_ranks[team_id],
                stl_ranks[team_id], blk_ranks[team_id],
                team_id, season_val, as_of_str,
            ))

    logger.info(f"Defense ratings computed for {len(team_avgs)} teams as of {as_of}")


def refresh_defense_ratings():
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT season FROM games WHERE status = 'final'")
        seasons = [r["season"] for r in cur.fetchall()]

    for season in seasons:
        compute_defense_ratings(season=season, as_of=date.today())

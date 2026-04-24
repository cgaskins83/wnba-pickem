"""
Compute team defensive ratings from player_logs — SQLite version.
No external API needed.

Strategy:
  1. Compute per-player-game averages allowed by each team (last 200 opponent logs).
  2. Store raw averages in drtg (pts) and temporary raw values for reb/ast/3pm.
  3. Rank all teams 1=stingiest and update rank columns.
"""
import logging
from datetime import date
from db import get_conn

logger = logging.getLogger(__name__)


def compute_defense_ratings(season: int = None, as_of: date = None):
    if as_of is None:
        as_of = date.today()
    as_of_str  = as_of.isoformat()
    season_val = season or 2025

    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id FROM teams")
        teams = [r["id"] for r in cur.fetchall()]

        # Step 1 — compute raw per-player-game allowed averages per team
        # Store pts_avg in drtg; reb/ast/3pm temporarily in their rank columns
        # (ranks are written in step 2 below, overwriting these floats)
        team_avgs = {}  # team_id → {pts, reb, ast, pm3}

        for team_id in teams:
            params = [team_id, as_of_str]
            season_filter = ""
            if season:
                season_filter = "AND g.season = ?"
                params.append(season)
            params.append(200)

            cur.execute(f"""
                SELECT pl.points, pl.rebounds, pl.assists, pl.threes_made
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
            rows = cur.fetchall()

            if len(rows) < 10:
                continue

            def mean(col):
                vals = [float(r[col] or 0) for r in rows]
                return round(sum(vals) / len(vals), 3)

            pts_avg = mean("points")
            reb_avg = mean("rebounds")
            ast_avg = mean("assists")
            pm3_avg = mean("threes_made")

            team_avgs[team_id] = {
                "pts": pts_avg,
                "reb": reb_avg,
                "ast": ast_avg,
                "pm3": pm3_avg,
            }

            # Insert raw drtg (pts allowed avg); rank columns start at NULL / 0
            # They will be updated with ranks in step 2
            conn.execute("""
                INSERT INTO team_defense_ratings
                  (team_id, season, as_of_date, drtg)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(team_id, season, as_of_date) DO UPDATE
                  SET drtg = excluded.drtg
            """, (team_id, season_val, as_of_str, pts_avg))

        if not team_avgs:
            logger.info("No team data available for defense ratings")
            return

        # Step 2 — rank teams for each stat (1 = allows fewest = best defense)
        def rank_asc(team_avgs_dict, key):
            """Return {team_id: rank} sorted ascending by stat (fewest = rank 1)."""
            ordered = sorted(team_avgs_dict.items(), key=lambda x: x[1][key])
            return {tid: i + 1 for i, (tid, _) in enumerate(ordered)}

        pts_ranks = rank_asc(team_avgs, "pts")
        reb_ranks = rank_asc(team_avgs, "reb")
        ast_ranks = rank_asc(team_avgs, "ast")
        pm3_ranks = rank_asc(team_avgs, "pm3")

        for team_id in team_avgs:
            conn.execute("""
                UPDATE team_defense_ratings
                SET opp_pts_rank = ?,
                    opp_reb_rank = ?,
                    opp_ast_rank = ?,
                    opp_3pm_rank = ?
                WHERE team_id = ? AND season = ? AND as_of_date = ?
            """, (
                pts_ranks[team_id], reb_ranks[team_id],
                ast_ranks[team_id], pm3_ranks[team_id],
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
